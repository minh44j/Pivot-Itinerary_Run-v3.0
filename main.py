#!/usr/bin/env python3
"""
Pivot Itinerary Automation — cloud runner (GitHub Actions).
=========================================================================
Runs on a schedule. For each NEW qualifying ticket email:
  scan Gmail -> extract -> QC gate -> render EXACT Playwright PDF
  (generate_itinerary_v3.py) -> upload to Drive -> email PDF back to cs@ -> log.

Reading/searching cs@ uses gmail.readonly (no message is ever modified, replied
to, forwarded, or deleted). Outbound delivery is a deliberate, narrowly-scoped
exception approved by Minh on 2026-06-08: the SAME impersonated cs@ account also
holds gmail.send, used SOLELY to email the finished booking-confirmation PDF back
to itself (self-email, "arrives in gmail inbox"). No other send/reply/forward
action is ever taken.

Auth: a Google service account with domain-wide delegation, impersonating
IMPERSONATE_USER (cs@pivottmc.com). See SETUP_GITHUB.md.

Environment variables (set as GitHub secrets):
  GOOGLE_SA_JSON       full service-account JSON (string)
  IMPERSONATE_USER     cs@pivottmc.com (default self-email recipient too)
  DRIVE_OUTPUT_FOLDER  Drive folder ID for output PDFs
  AKBAR_FOLDER_NAME    e.g. "Pivot AI - Ticket PDFs"   (optional)
  NOTIFY_TO            override recipient (defaults to IMPERSONATE_USER) (optional)
  SEARCH_WINDOW        Gmail window, default "newer_than:2d" (optional)
"""
import os
import io
import json
import base64
import traceback
from email.message import EmailMessage
from datetime import datetime, timezone

import google.auth
from google.auth import iam
from google.auth.transport.requests import Request
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload, MediaFileUpload

import extractors
from generate_itinerary_v3 import build_pdf, booking_refs, COMPANY_WEBSITE
import email_templates
import manual_sheet

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/drive",
]
LOG_FILE = "processed_ids.json"
# Separate dedup log for the disruption watch (cancellation / schedule-change
# alerts). Same public-safe convention as processed_ids.json: message_id only.
DISRUPTION_LOG_FILE = "disruption_ids.json"
# Dedup log for manual-review flags (message_id only) so a booking that keeps
# failing extraction is emailed ONCE, not on every poll.
FLAGGED_LOG_FILE = "flagged_ids.json"
# Revision counter, so a reissued booking's PDF can say which copy it is. Keyed
# on a truncated SHA-256 of the reference (extractors.revision_key) — the repo is
# public, so no PNR goes in here.
REVISION_LOG_FILE = "revision_ids.json"
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(PROJECT_DIR, "out")
# Transient 5xx / rate-limit responses from Google get retried with exponential
# backoff by googleapiclient when num_retries is passed to each API execute call.
API_RETRIES = 4
# Static India health-declaration guide, appended as extra page(s) to the
# itinerary PDF when a booking is an international arrival into India
# (see extractors.india_arrival).
AIR_SUVIDHA_PDF = os.path.join(PROJECT_DIR, "air_suvidha", "air_suvidha_guide.pdf")


def _append_air_suvidha(pdf_path):
    """Append the Air Suvidha guide's page(s) onto the itinerary PDF IN PLACE,
    so the single file (Drive + email) carries both. No-op if the guide asset
    is missing (fails safe — the itinerary still ships on its own)."""
    if not os.path.exists(AIR_SUVIDHA_PDF):
        return
    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter()
    for page in PdfReader(pdf_path).pages:
        writer.add_page(page)
    for page in PdfReader(AIR_SUVIDHA_PDF).pages:
        writer.add_page(page)
    tmp_path = pdf_path + ".tmp"
    with open(tmp_path, "wb") as f:
        writer.write(f)
    os.replace(tmp_path, pdf_path)


# ── auth ──────────────────────────────────────────────────────────────────
# Two supported modes (both impersonate cs@ via domain-wide delegation):
#   1. KEYLESS (Workload Identity Federation) — preferred. No downloadable key.
#      GitHub Actions gets ADC via google-github-actions/auth; we then mint a
#      DWD token for cs@ using the IAM Credentials API (signBlob), so the service
#      account never needs an exported JSON key. Requires env SERVICE_ACCOUNT_EMAIL
#      and the SA holding roles/iam.serviceAccountTokenCreator on itself.
#   2. KEY (fallback) — set env GOOGLE_SA_JSON to the full service-account JSON.
def _creds_for(subject, scopes):
    """Build delegated credentials impersonating `subject` (a domain user)."""
    if os.environ.get("GOOGLE_SA_JSON"):                       # exported key
        info = json.loads(os.environ["GOOGLE_SA_JSON"])
        return service_account.Credentials.from_service_account_info(
            info, scopes=scopes, subject=subject)
    # keyless WIF: sign via IAM Credentials API (no private key)
    sa_email = os.environ["SERVICE_ACCOUNT_EMAIL"]
    source_creds, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"])
    signer = iam.Signer(Request(), source_creds, sa_email)
    return service_account.Credentials(
        signer=signer, service_account_email=sa_email,
        token_uri="https://oauth2.googleapis.com/token",
        scopes=scopes, subject=subject)


def _env(name, default=""):
    """Environment value with surrounding whitespace stripped.

    GitHub Secrets silently preserve a trailing newline or space when a value is
    pasted, and the UI cannot show it. For an address that becomes an OAuth
    impersonation subject that is fatal but almost impossible to spot: Google
    rejects it with `invalid_request: Invalid impersonation "sub" field`, which
    reads like the account is wrong rather than the string being malformed
    (2026-08-08 outage). Strip every such value at the boundary instead.
    """
    raw = os.environ.get(name) or default
    val = raw.strip()
    if raw != val:
        # Name the variable, never the value — this log is public (§11).
        print(json.dumps({"env_whitespace_stripped": name}))
    return val


def _services():
    creds = _creds_for(_env("IMPERSONATE_USER"), SCOPES)         # reads inbox as cs@
    return build("gmail", "v1", credentials=creds, cache_discovery=False), \
        build("drive", "v3", credentials=creds, cache_discovery=False)


def _sender_gmail():
    """Gmail service that SENDS the confirmation. Defaults to cs@ (IMPERSONATE_USER)
    unless SENDER_USER is set to another address in the same domain."""
    sender = _env("SENDER_USER") or _env("IMPERSONATE_USER")
    creds = _creds_for(sender, ["https://www.googleapis.com/auth/gmail.send"])
    return build("gmail", "v1", credentials=creds, cache_discovery=False), sender


# ── processed log (message ids only — no passenger PII in the repo) ────────
def load_log():
    if os.path.exists(LOG_FILE):
        with open(LOG_FILE) as f:
            return json.load(f)
    return {"processed": []}


def save_log(log):
    with open(LOG_FILE, "w") as f:
        json.dump(log, f, indent=2)


def processed_ids(log):
    return {e["message_id"] for e in log["processed"]}


# ── disruption-watch log (message ids only — same public-safe convention) ──
def load_disruption_log():
    if os.path.exists(DISRUPTION_LOG_FILE):
        with open(DISRUPTION_LOG_FILE) as f:
            return json.load(f)
    return {"alerted": []}


def save_disruption_log(log):
    with open(DISRUPTION_LOG_FILE, "w") as f:
        json.dump(log, f, indent=2)


# ── manual-review dedup log (message ids only — same public-safe convention) ──
# A booking that fails qc_check is NOT marked processed (only successes are), so
# without this log the same failing email would be re-flagged and re-emailed on
# every poll. This records which message_ids have already been flagged so each is
# emailed exactly ONCE.
def load_flagged_log():
    if os.path.exists(FLAGGED_LOG_FILE):
        with open(FLAGGED_LOG_FILE) as f:
            return json.load(f)
    return {"flagged": []}


def save_flagged_log(log):
    with open(FLAGGED_LOG_FILE, "w") as f:
        json.dump(log, f, indent=2)


# ── revision counter (hashed reference -> how many copies issued) ─────────────
# Two PDFs for one booking used to be indistinguishable: same reference, same
# "Booked On", nothing to say which was current — so a passenger could travel on
# a superseded print-out (8JS4ID and 8JVF9L were both reissued in Sep 2026).
def load_revision_log():
    if os.path.exists(REVISION_LOG_FILE):
        with open(REVISION_LOG_FILE) as f:
            return json.load(f)
    return {"revisions": {}}


def save_revision_log(log):
    with open(REVISION_LOG_FILE, "w") as f:
        json.dump(log, f, indent=2)


def next_revision(log, data):
    """Count this render and return which copy it is (1 = first issue).

    Returns 0 when the booking has no usable reference — the caller then prints
    no revision at all, which is right: a number we cannot tie to a booking would
    be worse than none (§7).
    """
    key = extractors.revision_key(booking_refs(data) or [data.get("pnr", "")])
    if not key:
        return 0
    n = int(log.setdefault("revisions", {}).get(key, 0)) + 1
    log["revisions"][key] = n
    return n


# ── gmail helpers ──────────────────────────────────────────────────────────
def _header(msg, name):
    for h in msg["payload"].get("headers", []):
        if h["name"].lower() == name.lower():
            return h["value"]
    return ""


def _html_to_text(h):
    """HTML -> text, mapping table cells/rows/blocks to newlines so the parsers
    see fields on separate lines (matches the format the extractors were tuned on)."""
    import re as _re
    import html as _html
    h = _re.sub(r"(?is)<(script|style|head).*?</\1>", " ", h)
    h = _re.sub(r"(?i)<br\s*/?>", "\n", h)
    h = _re.sub(r"(?i)</(td|th|tr|div|p|li|h[1-6]|table)\s*>", "\n", h)
    h = _re.sub(r"<[^>]+>", " ", h)
    h = _html.unescape(h)
    h = _re.sub(r"[ \t\xa0]+", " ", h)
    return "\n".join(ln.strip() for ln in h.splitlines() if ln.strip())


def _plain_body(msg):
    """Return the RAW body for the extractors (HTML preferred). The extractors
    flatten or cell-parse internally — Alhind needs the HTML table structure,
    aJet/Pegasus flatten it themselves. Some portals (e.g. Alhind) put the HTML
    in the text/plain part, so we treat anything HTML-ish as HTML."""
    plain, html_raw = [], []

    def walk(part):
        mime = part.get("mimeType", "")
        data = part.get("body", {}).get("data")
        if data and mime in ("text/plain", "text/html"):
            decoded = base64.urlsafe_b64decode(data).decode("utf-8", "ignore")
            (plain if mime == "text/plain" else html_raw).append(decoded)
        for p in part.get("parts", []) or []:
            walk(p)

    walk(msg["payload"])
    html_join = "\n".join(html_raw).strip()
    plain_join = "\n".join(plain).strip()
    # Prefer real HTML; fall back to a plain part only if it carries HTML too.
    if html_join:
        return html_join
    return plain_join


def _email_date_ddmon(msg):
    from datetime import datetime, timezone
    epoch = int(msg["internalDate"]) / 1000
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%d %b %Y")


def search_messages(gmail, portal, window):
    q = f'from:({portal["from"]}) subject:("{portal["subject"]}") {window}'
    res = gmail.users().messages().list(userId="me", q=q, maxResults=25).execute(num_retries=API_RETRIES)
    return [m["id"] for m in res.get("messages", [])]


# ── Akbar PDF -> text ────────────────────────────────────────────────────
# ROOT CAUSE (found 2026-06-18): the "Pivot AI - Ticket PDFs" Drive folder is
# fed by a separate, external upload pipeline that silently stopped on
# 2026-06-06 (12 days stale at time of discovery) -- every Akbar Drive lookup
# after that date correctly found no safely-matched file. This was not a bug
# in the matching window; it was a dead upstream pipeline outside this repo.
#
# FIX: Akbar's "Booking Success" emails carry the ticket PDF as a direct
# Gmail attachment (filename "TKT_<ref>.pdf") -- confirmed by inspecting 3
# live emails on 2026-06-18. This is now the PRIMARY source: it travels with
# the email itself, so it can never be stale, and needs no extra scope (still
# plain gmail.readonly). The old Drive-folder lookup is kept only as a
# fallback for the rare case an Akbar email arrives with no attachment.
def akbar_attachment_text(gmail, msg, with_words=False):
    """Text of the email's own PDF attachment.

    With with_words=True also returns pdfplumber's word boxes, which carry the
    X-positions needed to tell a departure terminal from an arrival one (see
    extractors.akbar_terminals_from_words). Default stays text-only so the
    Turkish Airlines path and the diagnostic tools are unaffected.
    """
    import pdfplumber

    def find_pdf_attachment_id(part):
        filename = (part.get("filename") or "")
        mime = part.get("mimeType") or ""
        att_id = part.get("body", {}).get("attachmentId")
        if att_id and (mime == "application/pdf" or filename.lower().endswith(".pdf")):
            return att_id
        for p in part.get("parts", []) or []:
            found = find_pdf_attachment_id(p)
            if found:
                return found
        return None

    att_id = find_pdf_attachment_id(msg["payload"])
    if not att_id:
        return ("", []) if with_words else ""   # no attachment — caller falls back to Drive
    raw = gmail.users().messages().attachments().get(
        userId="me", messageId=msg["id"], id=att_id).execute(num_retries=API_RETRIES)
    data = base64.urlsafe_b64decode(raw["data"])
    text, words = "", []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for pageno, page in enumerate(pdf.pages):
            text += (page.extract_text() or "") + "\n"
            if with_words:
                for w in page.extract_words():
                    w["page"] = pageno
                    words.append(w)
    return (text, words) if with_words else text


# ── Akbar Drive PDF -> text (FALLBACK ONLY — see akbar_attachment_text) ────
def akbar_pdf_text(drive, msg_date_str, msg_epoch=None):
    import pdfplumber
    folder_name = os.environ.get("AKBAR_FOLDER_NAME", "Pivot AI - Ticket PDFs")
    fres = drive.files().list(q=f"name='{folder_name}' and mimeType='application/vnd.google-apps.folder'",
                              fields="files(id)").execute(num_retries=API_RETRIES).get("files", [])
    if not fres:
        return ""
    folder_id = fres[0]["id"]
    q = f"'{folder_id}' in parents and name contains 'AKBAR_' and mimeType='application/pdf'"
    files = drive.files().list(q=q, fields="files(id,name,modifiedTime)",
                               orderBy="modifiedTime desc").execute(num_retries=API_RETRIES).get("files", [])
    if not files:
        return ""
    # SAFETY: never silently fall back to "whatever's newest in the whole
    # folder" — that can be an old/sample/unrelated PDF and would attach a
    # STALE booking's PNR/passengers to a brand-new email (the <ref>
    # incident). Only accept a file whose name contains the email's date
    # string (±1 day, for timezone drift) or one modified within 48h of the
    # email's own arrival. If neither matches, return "" so qc_check flags
    # the booking for manual review instead of mis-attributing data.
    from datetime import timedelta
    date_candidates = {msg_date_str}
    if msg_epoch is not None:
        base = datetime.fromtimestamp(msg_epoch, timezone.utc)
        date_candidates.add((base - timedelta(days=1)).strftime("%Y-%m-%d"))
        date_candidates.add((base + timedelta(days=1)).strftime("%Y-%m-%d"))
    exact = [f for f in files if any(c in f["name"] for c in date_candidates)]
    pick = exact[0] if exact else None
    if pick is None and msg_epoch is not None:
        def _age_seconds(f):
            ts = f["modifiedTime"]
            fmt = "%Y-%m-%dT%H:%M:%S.%fZ" if "." in ts else "%Y-%m-%dT%H:%M:%SZ"
            mt = datetime.strptime(ts, fmt).replace(tzinfo=timezone.utc)
            return abs((mt - datetime.fromtimestamp(msg_epoch, timezone.utc)).total_seconds())
        close = [f for f in files if _age_seconds(f) <= 48 * 3600]   # within 48h of the email
        pick = min(close, key=_age_seconds) if close else None
    if pick is None:
        return ""   # no safely-matched file — do NOT guess
    buf = io.BytesIO()
    dl = MediaIoBaseDownload(buf, drive.files().get_media(fileId=pick["id"]))
    done = False
    while not done:
        _, done = dl.next_chunk()
    buf.seek(0)
    text = ""
    with pdfplumber.open(buf) as pdf:
        for page in pdf.pages:
            text += (page.extract_text() or "") + "\n"
    return text


# ── Drive upload ───────────────────────────────────────────────────────────
def upload_to_drive(drive, pdf_path, date_sub):
    parent = os.environ["DRIVE_OUTPUT_FOLDER"]
    # find/create date subfolder
    q = (f"'{parent}' in parents and name='{date_sub}' "
         f"and mimeType='application/vnd.google-apps.folder'")
    found = drive.files().list(q=q, fields="files(id)").execute(num_retries=API_RETRIES).get("files", [])
    sub_id = found[0]["id"] if found else drive.files().create(
        body={"name": date_sub, "mimeType": "application/vnd.google-apps.folder", "parents": [parent]},
        fields="id").execute(num_retries=API_RETRIES)["id"]
    media = MediaFileUpload(pdf_path, mimetype="application/pdf")
    f = drive.files().create(
        body={"name": os.path.basename(pdf_path), "parents": [sub_id]},
        media_body=media, fields="id,webViewLink").execute(num_retries=API_RETRIES)
    return f.get("webViewLink", "")


# ── email delivery: cs@ self-emails the finished PDF (gmail.send, scoped) ──
# Approved 2026-06-08: cs@ keeps gmail.readonly for all reading/searching (no
# message is ever touched, replied to, forwarded, or deleted). It additionally
# holds gmail.send for exactly ONE purpose — emailing the finished PDF back to
# itself so the confirmation "arrives in gmail inbox" alongside the source email.
def email_pdf(send_gmail, sender, pdf_path, data, source_ref="", to=None, cc=None):
    to = to or _env("NOTIFY_TO") or sender                 # default recipient = sender (manual form: the submitter)
    m = EmailMessage()
    m["Subject"] = email_templates.confirmation_subject(data)
    m["From"] = sender                                     # SENDER_USER or cs@
    m["To"] = to
    if cc:
        m["Cc"] = cc
    m.set_content(email_templates.confirmation_text(data, source_ref))     # text/plain fallback
    logo = _email_logo_bytes()
    m.add_alternative(email_templates.confirmation_html(data, source_ref, logo_cid=("pivotlogo" if logo else None)),
                      subtype="html")                      # branded HTML
    if logo:                                               # inline feather (cid, not data:)
        m.get_payload()[-1].add_related(logo, "image", "png", cid="<pivotlogo>", disposition="inline")
    # pdf_path is a single file by this point — main() already merged the Air
    # Suvidha guide's page(s) into it (via _append_air_suvidha) for India-arrival
    # bookings, so there is only ever one attachment here.
    with open(pdf_path, "rb") as f:
        m.add_attachment(f.read(), maintype="application", subtype="pdf",
                         filename=os.path.basename(pdf_path))
    raw = base64.urlsafe_b64encode(m.as_bytes()).decode("ascii")
    send_gmail.users().messages().send(userId="me", body={"raw": raw}).execute(num_retries=API_RETRIES)
    return True


# ── manual-review notifications: private digest to Minh (inbox only) ────────
# When a booking fails qc_check (or its email failed), it must NOT vanish into a
# bare count in the public Action log — someone has to know to process it by hand.
# This sends ONE private digest per run to the cs@ inbox. Because it stays in the
# inbox (never the public repo/log), it can safely carry the subject + message_id
# needed to locate and fix each booking.
def email_flags(send_gmail, sender, flagged):
    if not flagged:
        return False
    to = _env("NOTIFY_TO") or sender
    m = EmailMessage()
    m["Subject"] = email_templates.flags_subject(flagged)
    m["From"] = sender
    m["To"] = to
    m.set_content(email_templates.flags_text(flagged))   # plain-text fallback
    logo = _email_logo_bytes()
    m.add_alternative(email_templates.flags_html(flagged, logo_cid=("pivotlogo" if logo else None)),
                      subtype="html")              # branded technical HTML
    if logo:                                       # inline feather (cid, not data:)
        m.get_payload()[-1].add_related(logo, "image", "png", cid="<pivotlogo>", disposition="inline")
    raw = base64.urlsafe_b64encode(m.as_bytes()).decode("ascii")
    send_gmail.users().messages().send(userId="me", body={"raw": raw}).execute(num_retries=API_RETRIES)
    return True


# ── disruption watch: catch cancellations / schedule changes ────────────────
# The confirmation flow above only matches NEW ticket confirmations from the 4
# portals. Cancellation and schedule-change emails have different subjects, so
# they were invisible to the automation and kept getting missed. This does a
# READ-ONLY subject-keyword scan of the whole inbox (gmail.readonly — no message
# is opened, replied to, forwarded, or modified) and returns any NEW match not
# yet alerted. main() raises ONE private ACTION-REQUIRED digest to cs@ for them.
def scan_disruptions(gmail, alerted_ids, alerted_keys=None):
    """Return alert dicts for NEW cancellation / schedule-change emails anywhere in
    the mailbox. Gmail's subject query is the coarse net; extractors.disruption_match()
    is the authoritative filter.

    NOT restricted to in:inbox on purpose — real schedule-change emails (e.g. IndiGo
    "Your Revised IndiGo Itinerary") are auto-labelled "Airline Updates" and skip the
    inbox, which is a big part of why they get missed. We exclude our OWN sent mail
    and automation sender (BOTH company domains) so the alert can never trigger on itself
    or on a cancellation request WE sent to a portal. Window is dedicated + a little
    wider (default 2d) since missing a disruption is worse than reprocessing.

    Never breaks the confirmation run — the caller wraps this in try/except."""
    window = os.environ.get("DISRUPTION_WINDOW") or "newer_than:2d"
    terms = " OR ".join(f'subject:({t})' for t in extractors.DISRUPTION_QUERY_TERMS)
    q = (f"({terms}) {window} -in:sent -in:trash -in:spam -in:drafts "
         f"-from:pivot-travels.com -from:pivottmc.com")
    alerted_keys = alerted_keys or set()
    res = gmail.users().messages().list(
        userId="me", q=q, maxResults=50).execute(num_retries=API_RETRIES)
    alerts = []
    seen_keys = set()   # collapse re-sends that arrive within THIS same scan too
    for m in res.get("messages", []):
        mid = m["id"]
        if mid in alerted_ids:
            continue
        msg = gmail.users().messages().get(
            userId="me", id=mid, format="metadata",
            metadataHeaders=["Subject", "From", "Date"]).execute(num_retries=API_RETRIES)
        subject = _header(msg, "Subject")
        kw = extractors.disruption_match(subject)   # authoritative — Gmail matches loosely
        if not kw:
            continue
        sender = _header(msg, "From")
        snippet = (msg.get("snippet") or "")[:200]
        # Booking-level dedup: airlines re-send the SAME disruption for a booking
        # repeatedly, each a new message_id. Collapse those by keying on the
        # booking + disruption type + the notice's FLIGHT FACTS, so an identical
        # re-send is suppressed permanently while a genuinely new revision still
        # alerts. The key is hashed (never a raw PNR — this log is public).
        # No reliable PNR -> key is "" and we fall back to per-message alerting
        # (never silently drop a warning).
        category = extractors.disruption_category(subject, snippet, kw)
        key = extractors.disruption_dedup_key(subject, snippet, sender, category)
        if key and (key in alerted_keys or key in seen_keys):
            continue
        if key:
            seen_keys.add(key)
        alerts.append({
            "id": mid,
            "from": sender,
            "subject": subject,
            "date": _header(msg, "Date"),
            "keyword": kw,
            "snippet": snippet,
            "dedup_key": key,
        })
    return alerts


# The e-mail bodies live in email_templates.py (pure, so the offline tests can import them); this
# module only builds the message, attaches the logo + PDFs and sends it.
_EMAIL_LOGO = None


def _email_logo_bytes():
    """Feather logo bytes for the alert email, embedded as an inline CID part (NOT
    a data: URI — Outlook strips data: images from the body and dumps them as a
    junk attachment). Prefers the small 'logo_email.png' (~11KB) over the 1.7MB
    print logo. Cached; b'' if missing (header falls back to the wordmark alone)."""
    global _EMAIL_LOGO
    if _EMAIL_LOGO is None:
        _EMAIL_LOGO = b""
        for name in (os.path.join("assets", "brand", "feather_email.png"), "logo_email.png", "logo.png"):
            try:
                with open(os.path.join(PROJECT_DIR, name), "rb") as f:
                    _EMAIL_LOGO = f.read()
                    break
            except Exception:
                pass
    return _EMAIL_LOGO


def email_disruptions(send_gmail, sender, alerts):
    """Send ONE private ACTION-REQUIRED digest of possible cancellation /
    schedule-change emails, so they stop getting buried. Colour-coded HTML
    (cancellation=red, schedule change=orange, delay=amber) with a plain-text
    fallback. Inbox-only (like email_flags), so it can safely name the subject +
    message id to locate each."""
    if not alerts:
        return False
    to = _env("DISRUPTION_NOTIFY_TO") or _env("NOTIFY_TO") or sender
    enriched = email_templates.enrich(alerts)
    m = EmailMessage()
    m["Subject"] = email_templates.disruption_subject(enriched)
    m["From"] = sender
    m["To"] = to
    m.set_content(email_templates.disruption_text(enriched))          # text/plain fallback
    logo = _email_logo_bytes()
    m.add_alternative(email_templates.disruption_html(enriched, logo_cid=("pivotlogo" if logo else None)),
                      subtype="html")                  # rich HTML
    # Embed the feather logo as an INLINE cid: image on the HTML part (renders
    # in-body in Outlook; a data: URI would be stripped into a junk attachment).
    if logo:
        m.get_payload()[-1].add_related(
            logo, "image", "png", cid="<pivotlogo>", disposition="inline")
    # Attach any auto-drafted REVISED itinerary PDFs (aJet schedule changes we
    # could rebuild). Best-effort: a bad path never blocks the alert.
    for a in enriched:
        path = a.get("revised_pdf")
        if path and os.path.exists(path):
            try:
                with open(path, "rb") as f:
                    m.add_attachment(f.read(), maintype="application", subtype="pdf",
                                     filename=os.path.basename(path))
            except Exception:
                pass
    raw = base64.urlsafe_b64encode(m.as_bytes()).decode("ascii")
    send_gmail.users().messages().send(userId="me", body={"raw": raw}).execute(num_retries=API_RETRIES)
    return True


# ── Pivot OS sync: push each produced itinerary to "Entries to Be Done" ─────
# Producer side of PIVOT_OS_INTEGRATION.md. Best-effort HTTPS POST (stdlib only,
# no new dependency). INERT until BOTH env vars are set, so it never affects runs
# until Minhaj configures the secret. PII travels only to the configured endpoint
# over TLS with a Bearer token; it is NEVER printed to the public Action log.
#   PIVOT_OS_SYNC_URL     e.g. https://<pivot-os-host>/api/itinerary-sync
#   PIVOT_OS_SYNC_SECRET  shared Bearer secret (== ITINERARY_SYNC_SECRET on their side)
def notify_pivot_os(booking, pdf_url="", event="itinerary.created", source_ref="", dry_run=None):
    """POST one itinerary event to Pivot OS. Returns a short outcome string
    ('ok' | 'duplicate' | 'http-<code>' | 'error'), or None if not configured.
    Never raises — a sync failure must not affect the itinerary run.
    dry_run=True (or env PIVOT_OS_DRY_RUN) adds the X-Dry-Run header so Pivot OS
    validates + echoes the mapping WITHOUT persisting — for a cautious first run."""
    url = os.environ.get("PIVOT_OS_SYNC_URL")
    secret = os.environ.get("PIVOT_OS_SYNC_SECRET")
    if not url or not secret:
        return None
    if dry_run is None:
        dry_run = bool(os.environ.get("PIVOT_OS_DRY_RUN"))
    import urllib.request
    import urllib.error
    payload = extractors.pivot_os_payload(booking, pdf_url, event, source_ref)
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {secret}",
        "Idempotency-Key": payload["idempotency_key"],
    }
    if dry_run:
        headers["X-Dry-Run"] = "1"
    req = urllib.request.Request(url, data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            try:
                data = json.loads(resp.read().decode("utf-8") or "{}")
            except Exception:
                data = {}
            if isinstance(data, dict) and data.get("status") == "duplicate":
                return "duplicate"       # PNR already a saved booking — expected, not an error
            code = resp.getcode()
            return "ok" if 200 <= code < 300 else f"http-{code}"
    except urllib.error.HTTPError as e:
        return f"http-{e.code}"          # 400/401/503/500 — retried next run if transient
    except Exception:
        return "error"


# ── one-off backfill: re-send every processed booking to Pivot OS ───────────
# processed_ids.json holds ONLY message ids (privacy), so the backfill rebuilds
# each booking from its source email (fetch → detect portal → re-extract), then
# POSTs itinerary.created. Idempotent (upsert by idempotency_key = the same
# "<pnr>:confirmed:<message_id>" a normal send uses), so re-runs and overlap with
# the live poll never duplicate; PNRs already SAVED in Pivot OS are auto-hidden
# on their side. Set PIVOT_OS_DRY_RUN=1 to preview without persisting. Runs from
# CI (needs Google creds + egress). Public-safe summary: counts only.
def _portal_for(msg):
    subj = _header(msg, "Subject").lower()
    frm = _header(msg, "From").lower()
    for p in extractors.PORTALS:
        if p["subject"].lower() in subj and p["from"].lower() in frm:
            return p
    return None


def _find_drive_pdf(drive, pnr):
    """Best-effort: the branded PDF is uploaded as '<PNR>.pdf'. Return its Drive
    webViewLink (newest match), or '' if not found."""
    # Files are named '<PNR> - <Passenger>.pdf' (2026-11-18); older ones are '<PNR>.pdf'. 'name contains' matches both.
    ref = "".join(c for c in str(pnr) if c.isalnum() or c in "_-")
    if not ref:
        return ""
    try:
        files = drive.files().list(
            q=f"name contains '{ref}' and mimeType='application/pdf' and trashed=false",
            fields="files(id,webViewLink,modifiedTime)", orderBy="modifiedTime desc",
            pageSize=5).execute(num_retries=API_RETRIES).get("files", [])
    except Exception:
        return ""
    return files[0].get("webViewLink", "") if files else ""


def backfill_pivot_os():
    if not (os.environ.get("PIVOT_OS_SYNC_URL") and os.environ.get("PIVOT_OS_SYNC_SECRET")):
        print(json.dumps({"backfill": "skipped", "reason": "PIVOT_OS_SYNC_URL/SECRET not set"}))
        return
    gmail, drive = _services()
    dry = bool(os.environ.get("PIVOT_OS_DRY_RUN"))
    ids = [e["message_id"] for e in load_log()["processed"]]
    try:
        cap = int(os.environ.get("BACKFILL_LIMIT") or "0")   # 0 = all (for a small test run)
    except ValueError:
        cap = 0
    if cap:
        ids = ids[:cap]
    t = {"total": len(ids), "sent": 0, "duplicate": 0, "skipped": 0, "error": 0, "dry_run": dry}
    for mid in ids:
        try:
            msg = gmail.users().messages().get(
                userId="me", id=mid, format="full").execute(num_retries=API_RETRIES)
        except Exception:
            t["skipped"] += 1                     # email gone / inaccessible
            continue
        portal = _portal_for(msg)
        if not portal:
            t["skipped"] += 1
            continue
        try:
            if portal["source"] == "drive_pdf":
                src = akbar_attachment_text(gmail, msg)
                if not src:
                    epoch = int(msg["internalDate"]) / 1000
                    date_str = datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%d")
                    src = akbar_pdf_text(drive, date_str, msg_epoch=epoch)
            else:
                src = _plain_body(msg)
            data = portal["fn"](src, {"date": _email_date_ddmon(msg)})
            data["portal"] = data.get("portal") or portal["name"]
            if extractors.qc_check(data):
                t["skipped"] += 1                 # can't rebuild cleanly — don't guess
                continue
            res = notify_pivot_os(data, _find_drive_pdf(drive, data.get("pnr", "")),
                                  "itinerary.created", mid, dry_run=dry)
            if res == "ok":
                t["sent"] += 1
            elif res == "duplicate":
                t["duplicate"] += 1
            else:
                t["error"] += 1
        except Exception:
            t["error"] += 1
    print(json.dumps({"pivot_os_backfill": t}, indent=2))


# ── auto-draft a REVISED itinerary on an aJet schedule change / cancellation ──
# When a disruption alert is an aJet change we can parse, rebuild the ORIGINAL
# booking (find its ticket email in cs@ by PNR, re-extract full pax/baggage/
# segments), patch ONLY the affected leg with the new flight/times, and render a
# fresh branded PDF for staff to VERIFY and forward. Safe-by-default: ANY
# uncertainty — can't parse the change, can't find the original booking, no leg
# matches, or QC fails — returns None and the alert ships with no draft. The
# draft is a convenience for the human who already reviews every alert; it is
# never sent to a client automatically.
def _find_original_ajet_booking(gmail, pnr):
    """Locate the original aJet ticket email for `pnr` in cs@ and re-extract it to
    a full finalised booking dict. Returns None if not found / not confidently the
    same PNR."""
    q = (f'from:onlineticket@mail.ajet.com subject:"Ticket information" {pnr} '
         f'-in:sent -in:trash')
    res = gmail.users().messages().list(
        userId="me", q=q, maxResults=5).execute(num_retries=API_RETRIES)
    for m in res.get("messages", []):
        msg = gmail.users().messages().get(
            userId="me", id=m["id"], format="full").execute(num_retries=API_RETRIES)
        booking = extractors.extract_ajet(_plain_body(msg), {"date": _email_date_ddmon(msg)})
        if (booking.get("pnr") or "").upper() == pnr.upper():
            booking["portal"] = "aJet"
            return booking
    return None


def build_revised_itinerary(gmail, alert):
    """Return a path to a freshly rendered REVISED itinerary PDF for a disruption
    `alert`, or None if one can't be produced confidently. aJet only for now."""
    if "onlineticket@mail.ajet.com" not in (alert.get("from") or "").lower():
        return None
    try:
        msg = gmail.users().messages().get(
            userId="me", id=alert["id"], format="full").execute(num_retries=API_RETRIES)
        change = extractors.extract_ajet_change(_plain_body(msg))
        if not change or not change.get("pnr"):
            return None
        booking = _find_original_ajet_booking(gmail, change["pnr"])
        if not booking:
            return None
        if not extractors.apply_flight_change(booking, change):
            return None                        # no leg matched — don't guess
        if extractors.qc_check(booking):
            return None                        # patched booking failed QC — abort
        # Scenario-based header pill (colour matches the alert coding): a cancelled
        # flight was rebooked onto a new one; else reschedule / delay; else generic.
        booking["doc_status"] = {"cancelled": "rebooked", "rescheduled": "rescheduled",
                                 "delayed": "delayed"}.get(change.get("status"), "revised")
        pnr = "".join(c for c in str(booking["pnr"]) if c.isalnum() or c in "_-") or "UNKNOWN"
        out_dir = os.path.join(OUT_DIR, "revised", datetime.now().strftime("%Y-%m-%d"))
        os.makedirs(out_dir, exist_ok=True)
        _rev_log = load_revision_log()
        booking["revision"] = next_revision(_rev_log, booking)
        save_revision_log(_rev_log)
        pdf_path = build_pdf(booking, out_dir, project_dir=PROJECT_DIR)
        revised = os.path.join(out_dir, f"REVISED-{os.path.basename(pdf_path)}")
        os.replace(pdf_path, revised)
        if extractors.india_arrival(booking):
            _append_air_suvidha(revised)       # keep the guide on India arrivals
        # Notify Pivot OS this booking changed (event=revised; best-effort, no-op
        # if unconfigured). The saved-booking side surfaces it as "review".
        try:
            notify_pivot_os(booking, "", "itinerary.revised", alert.get("id", ""))
        except Exception:
            pass
        return revised
    except Exception:
        return None                            # fail safe — alert still ships


# ── main ───────────────────────────────────────────────────────────────────

# ── manual itinerary sheet (a person types a ticket into a Google Sheet -> PDF) ──────────
# See manual_form/README.md. The sheet is read with its OWN credential (spreadsheets scope) built only when
# MANUAL_SHEET_ID is set, so a scope that has not been approved yet can never break the Gmail/Drive run.
def _sheets_service():
    creds = _creds_for(_env("IMPERSONATE_USER"), ["https://www.googleapis.com/auth/spreadsheets"])
    return build("sheets", "v4", credentials=creds, cache_discovery=False)


def _a1(cell):
    """(row, col) -> 'B28'."""
    return f"{cell[1]}{cell[0]}"


def process_manual_sheet(drive, send_gmail, sender, revision_log):
    """Build the booking typed into the sheet when its BUILD NOW cell is chosen. Returns COUNTS only
    (public-safe). The request is CLAIMED first (BUILD NOW cleared, status 'Building'), so a crash can never
    produce a duplicate PDF; on success the inputs are wiped for the next booking, on a problem they are
    LEFT in place so the person fixes them where they are and chooses BUILD NOW again."""
    sid = _env("MANUAL_SHEET_ID")
    out = {"built": 0, "rejected": 0, "errors": 0}
    sheets = _sheets_service()
    tab = manual_sheet.SHEET_TAB
    vals = sheets.spreadsheets().values()
    grid = vals.get(spreadsheetId=sid, range=f"'{tab}'!{manual_sheet.GRID_RANGE}",
                    valueRenderOption="UNFORMATTED_VALUE").execute(num_retries=API_RETRIES).get("values", [])
    if not manual_sheet.build_requested(grid):
        return out

    def put(cell, text, sheet_tab=tab):
        vals.update(spreadsheetId=sid, range=f"'{sheet_tab}'!{_a1(cell)}", valueInputOption="RAW",
                    body={"values": [[text]]}).execute(num_retries=API_RETRIES)

    def log(pnr, result, to):
        try:
            vals.append(spreadsheetId=sid, range=f"'{manual_sheet.HISTORY_TAB}'!A:D", valueInputOption="RAW",
                        insertDataOption="INSERT_ROWS",
                        body={"values": [[datetime.now().strftime("%Y-%m-%d %H:%M"), pnr or "", result, to or ""]]}
                        ).execute(num_retries=API_RETRIES)
        except Exception:
            pass                                    # the history is a convenience; never block a build on it

    put(manual_sheet.TRIGGER_CELL, "")              # claim the request first
    put(manual_sheet.STATUS_CELL, "Building… (about a minute)")
    sheet_url = f"https://docs.google.com/spreadsheets/d/{sid}/edit"
    try:
        if manual_sheet.sheet_is_empty(grid):
            put(manual_sheet.STATUS_CELL, "NOT BUILT — the sheet is empty. Type the ticket, then choose BUILD NOW.")
            out["rejected"] += 1
            return out
        headers, row = manual_sheet.grid_to_form(grid)
        data, problems, info = manual_sheet.parse_row(headers, row)
        to = info.get("email") or ""
        if problems:
            put(manual_sheet.STATUS_CELL, "NOT BUILT — fix these, then choose BUILD NOW again:\n" + "\n".join(f"• {pr}" for pr in problems))
            if to and to.lower().rsplit("@", 1)[-1] in manual_sheet.ALLOWED_RECIPIENT_DOMAINS:
                m = EmailMessage()
                m["Subject"] = email_templates.manual_problem_subject(info)
                m["From"] = sender
                m["To"] = to
                m.set_content(email_templates.manual_problem_text(problems, info, sheet_url))
                logo = _email_logo_bytes()
                m.add_alternative(email_templates.manual_problem_html(problems, info, sheet_url, logo_cid=("pivotlogo" if logo else None)),
                                  subtype="html")
                if logo:
                    m.get_payload()[-1].add_related(logo, "image", "png", cid="<pivotlogo>", disposition="inline")
                send_gmail.users().messages().send(
                    userId="me", body={"raw": base64.urlsafe_b64encode(m.as_bytes()).decode("ascii")}).execute(num_retries=API_RETRIES)
            log(info.get("pnr"), f"NOT BUILT ({len(problems)} to fix)", to)
            out["rejected"] += 1
            return out
        date_sub = datetime.now().strftime("%Y-%m-%d")
        data["revision"] = next_revision(revision_log, data)
        pdf_path = build_pdf(data, os.path.join(OUT_DIR, date_sub), project_dir=PROJECT_DIR)
        if extractors.india_arrival(data):
            _append_air_suvidha(pdf_path)
        link = upload_to_drive(drive, pdf_path, date_sub)
        cs = _env("IMPERSONATE_USER") or sender
        email_pdf(send_gmail, sender, pdf_path, data, source_ref="manual sheet", to=to,
                  cc=(cs if cs and cs.lower() != to.lower() else None))
        vals.batchClear(spreadsheetId=sid, body={"ranges": [f"'{tab}'!{r}" for r in manual_sheet.CLEAR_RANGES]}
                        ).execute(num_retries=API_RETRIES)
        put(manual_sheet.STATUS_CELL, f"DONE {datetime.now().strftime('%d %b %H:%M')} — the PDF was e-mailed to {to}. "
                                      "The sheet is clear for the next booking. Check the PDF against the ticket before forwarding it.")
        log(info.get("pnr"), "DONE", to)
        out["built"] += 1
        try:
            notify_pivot_os(data, link, "itinerary.created", "manual-sheet")
        except Exception:
            pass
    except Exception as e:
        out["errors"] += 1
        try:
            put(manual_sheet.STATUS_CELL, f"ERROR ({type(e).__name__}) — nothing was sent. Your typing is still here; tell the admin.")
        except Exception:
            pass
    return out


def _col_letter(i):
    """0-based column index -> A, B, ... Z, AA ..."""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _send_manual_problems(send_gmail, sender, problems, info, url, via_form):
    """E-mail the plain-language fix list — only to a Pivot address (the list can echo typed values)."""
    to = info.get("email") or ""
    if not (to and to.lower().rsplit("@", 1)[-1] in manual_sheet.ALLOWED_RECIPIENT_DOMAINS):
        return
    m = EmailMessage()
    m["Subject"] = email_templates.manual_problem_subject(info)
    m["From"] = sender
    m["To"] = to
    m.set_content(email_templates.manual_problem_text(problems, info, url, via_form=via_form))
    logo = _email_logo_bytes()
    m.add_alternative(email_templates.manual_problem_html(problems, info, url, logo_cid=("pivotlogo" if logo else None),
                                                          via_form=via_form), subtype="html")
    if logo:
        m.get_payload()[-1].add_related(logo, "image", "png", cid="<pivotlogo>", disposition="inline")
    send_gmail.users().messages().send(
        userId="me", body={"raw": base64.urlsafe_b64encode(m.as_bytes()).decode("ascii")}).execute(num_retries=API_RETRIES)


def process_manual_form(drive, send_gmail, sender, revision_log, max_rows=5):
    """Build every new Google-Form submission (the 'Form responses' tab of the manual sheet). COUNTS only.
    A row is CLAIMED (status 'Building') before anything is built, so a crash cannot duplicate a PDF; the final
    status (DONE / NOT BUILT: ...) is written back to the row. A rejected row is final — the person submits the
    form again. Returns zeros when the Form has not been created yet (no such tab)."""
    sid = _env("MANUAL_SHEET_ID")
    out = {"built": 0, "rejected": 0, "errors": 0}
    sheets = _sheets_service()
    vals = sheets.spreadsheets().values()
    tab = manual_sheet.FORM_TAB
    try:
        values = vals.get(spreadsheetId=sid, range=f"'{tab}'!A1:ZZ2000", valueRenderOption="UNFORMATTED_VALUE"
                          ).execute(num_retries=API_RETRIES).get("values", [])
    except HttpError as e:
        if getattr(e.resp, "status", None) == 400:      # "Unable to parse range": the tab does not exist yet
            return out
        raise
    headers, status_col, pending = manual_sheet.form_pending(values)
    if not pending:
        return out
    col = _col_letter(status_col)
    if status_col >= len(headers):                       # first ever run: create the status column header
        vals.update(spreadsheetId=sid, range=f"'{tab}'!{col}1", valueInputOption="RAW",
                    body={"values": [[manual_sheet.STATUS_HEADER]]}).execute(num_retries=API_RETRIES)

    def put(rownum, text):
        vals.update(spreadsheetId=sid, range=f"'{tab}'!{col}{rownum}", valueInputOption="RAW",
                    body={"values": [[text]]}).execute(num_retries=API_RETRIES)

    def log(pnr, result, to):
        try:
            vals.append(spreadsheetId=sid, range=f"'{manual_sheet.HISTORY_TAB}'!A:D", valueInputOption="RAW",
                        insertDataOption="INSERT_ROWS",
                        body={"values": [[datetime.now().strftime("%Y-%m-%d %H:%M"), pnr or "", result, to or ""]]}
                        ).execute(num_retries=API_RETRIES)
        except Exception:
            pass

    form_url = _env("MANUAL_FORM_URL")
    for rownum, row in pending[:max_rows]:
        try:
            put(rownum, "Building…")                     # claim first
            data, problems, info = manual_sheet.parse_row(headers, row)
            to = info.get("email") or ""
            if problems:
                put(rownum, "NOT BUILT — " + " | ".join(problems))
                _send_manual_problems(send_gmail, sender, problems, info, form_url, via_form=True)
                log(info.get("pnr"), f"NOT BUILT ({len(problems)} to fix)", to)
                out["rejected"] += 1
                continue
            date_sub = datetime.now().strftime("%Y-%m-%d")
            data["revision"] = next_revision(revision_log, data)
            pdf_path = build_pdf(data, os.path.join(OUT_DIR, date_sub), project_dir=PROJECT_DIR)
            if extractors.india_arrival(data):
                _append_air_suvidha(pdf_path)
            link = upload_to_drive(drive, pdf_path, date_sub)
            cs = _env("IMPERSONATE_USER") or sender
            email_pdf(send_gmail, sender, pdf_path, data, source_ref="manual form", to=to,
                      cc=(cs if cs and cs.lower() != to.lower() else None))
            put(rownum, f"DONE {datetime.now().strftime('%d %b %H:%M')} — PDF e-mailed to {to}")
            log(info.get("pnr"), "DONE", to)
            out["built"] += 1
            try:
                notify_pivot_os(data, link, "itinerary.created", "manual-form")
            except Exception:
                pass
        except Exception as e:
            out["errors"] += 1
            try:
                put(rownum, f"ERROR ({type(e).__name__}) — nothing was sent; submit the form again or tell the admin.")
            except Exception:
                pass
    return out


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    gmail, drive = _services()
    send_gmail, sender = _sender_gmail()       # confirmation From-address (SENDER_USER or cs@)
    # SAFETY: a blank/unset SEARCH_WINDOW must NOT mean "scan everything".
    # An empty string is treated as the safe default (last 1 day).
    window = _env("SEARCH_WINDOW") or "newer_than:1d"
    # SAFETY: hard cap on how many PDFs one run may create, so a fresh log can
    # never blast the whole inbox. Default 15; override with MAX_PER_RUN.
    try:
        max_per_run = int(os.environ.get("MAX_PER_RUN") or "15")
    except ValueError:
        max_per_run = 15
    log = load_log()
    revision_log = load_revision_log()
    done_ids = processed_ids(log)
    created, skipped, flagged = [], [], []
    pivot_os = {"ok": 0, "duplicate": 0, "error": 0}   # Pivot OS sync tallies (public-safe)

    def _bump(outcome):
        if outcome in ("ok", "duplicate"):
            pivot_os[outcome] += 1
        elif outcome:                                  # http-4xx/5xx / error (None = not configured)
            pivot_os["error"] += 1

    for portal in extractors.PORTALS:
        if len(created) >= max_per_run:
            break
        for mid in search_messages(gmail, portal, window):
            if len(created) >= max_per_run:
                break
            if mid in done_ids:
                skipped.append(mid)
                continue
            try:
                msg = gmail.users().messages().get(userId="me", id=mid, format="full").execute(num_retries=API_RETRIES)
                subj = _header(msg, "Subject").lower()
                frm = _header(msg, "From").lower()
                if portal["subject"].lower() not in subj or portal["from"].lower() not in frm:
                    continue

                ctx = {"date": _email_date_ddmon(msg)}
                if portal["source"] == "drive_pdf":
                    # word boxes come along so terminals can be attributed to the
                    # departure vs arrival column by position
                    src, words = akbar_attachment_text(gmail, msg, with_words=True)
                    if not src:
                        epoch = int(msg["internalDate"]) / 1000
                        date_str = datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%d")
                        src = akbar_pdf_text(drive, date_str, msg_epoch=epoch)   # fallback: Drive
                        words = []                     # Drive fallback has no boxes -> blank
                    if words:
                        ctx["terminals"] = extractors.akbar_terminals_from_words(words)
                        ctx["codes"] = extractors.akbar_codes_from_words(words)
                        ctx["names"] = extractors.akbar_names_from_words(words)
                else:
                    src = _plain_body(msg)

                data = portal["fn"](src, ctx)
                data["portal"] = data.get("portal") or portal["name"]

                problem = extractors.qc_check(data)
                if problem:
                    flagged.append({"id": mid, "portal": portal["name"], "reason": problem,
                                    "subject": _header(msg, "Subject")})
                    continue

                pnr = "".join(c for c in str(data["pnr"]) if c.isalnum() or c in "_-") or "UNKNOWN"
                date_sub = datetime.now().strftime("%Y-%m-%d")
                # Count this copy BEFORE rendering: a reissue arrives as a new
                # email (new message_id), so it renders again and gets the next
                # number, which is what makes the newer PDF self-evidently newer.
                data["revision"] = next_revision(revision_log, data)
                pdf_path = build_pdf(data, os.path.join(OUT_DIR, date_sub), project_dir=PROJECT_DIR)
                if extractors.india_arrival(data):
                    _append_air_suvidha(pdf_path)   # single merged PDF: itinerary + guide

                link = upload_to_drive(drive, pdf_path, date_sub)

                # IDEMPOTENCY: record the booking as processed the moment its PDF is
                # on Drive — BEFORE emailing — and checkpoint the log to disk. If the
                # email send then fails (or the process dies), the next run will NOT
                # re-upload the PDF or re-send the email; the failed send is retried
                # best-effort and, if it still fails, surfaces as a manual-review flag.
                #
                # PRIVACY: this file is committed to a PUBLIC repo, so persist ONLY the
                # opaque Gmail message_id. PNR / passenger data / Drive links stay
                # private — they travel in the emailed confirmation (search cs@ for the
                # message_id via the email's "Source Ref" line).
                log["processed"].append({"message_id": mid})
                done_ids.add(mid)
                save_log(log)                                   # checkpoint per booking
                save_revision_log(revision_log)                 # same checkpoint
                try:
                    email_pdf(send_gmail, sender, pdf_path, data, source_ref=mid)
                except Exception as e:
                    flagged.append({"id": mid, "portal": portal["name"],
                                    "reason": f"email-failed: {e}",
                                    "subject": _header(msg, "Subject")})
                created.append({"pnr": data["pnr"], "portal": data["portal"], "link": link})
                # Push to Pivot OS "Entries to Be Done" (best-effort; inert until
                # configured; failure never affects the booking that already shipped).
                try:
                    _bump(notify_pivot_os(data, link, "itinerary.created", mid))
                except Exception:
                    _bump("error")
            except Exception as e:
                flagged.append({"id": mid, "portal": portal["name"],
                                "reason": f"error: {e}", "trace": traceback.format_exc()[-500:]})

    save_log(log)
    save_revision_log(revision_log)
    # Privately notify Minh of anything needing manual review (inbox only, never
    # the public log). A failure here must not break the run summary.
    # DEDUP: a flagged booking is never marked processed, so email ONLY the ones
    # not already flagged in a previous run — otherwise the same failing email is
    # re-sent every poll. Recorded only after a successful send.
    try:
        flog = load_flagged_log()
        already = {e["message_id"] for e in flog["flagged"]}
        new_flags = [f for f in flagged if f.get("id") and f["id"] not in already]
        if new_flags:
            email_flags(send_gmail, sender, new_flags)
            for f in new_flags:
                flog["flagged"].append({"message_id": f["id"]})
            save_flagged_log(flog)
    except Exception as e:
        print(json.dumps({"flag_email_error": str(e)[:120]}))

    # ── disruption watch ────────────────────────────────────────────────────
    # Alert on NEW cancellation / schedule-change emails so they stop getting
    # missed. Independent of the confirmation flow; de-duped by its own log
    # (message_id only, public-safe). The alert is recorded only AFTER a
    # successful send, so a failed send re-alerts next run rather than silently
    # dropping the warning. Fully wrapped: a disruption-watch failure must never
    # break the confirmation run or its summary.
    disruption_alerts = 0
    revised_drafts = 0
    try:
        dlog = load_disruption_log()
        alerted_ids = {e["message_id"] for e in dlog["alerted"]}
        alerted_keys = {e["key"] for e in dlog["alerted"] if e.get("key")}
        new_alerts = scan_disruptions(gmail, alerted_ids, alerted_keys)
        if new_alerts:
            # Try to auto-draft a REVISED itinerary for each alert (aJet only for
            # now; None whenever it can't be produced confidently). Attached to the
            # digest for the human to verify + forward.
            for a in new_alerts:
                a["revised_pdf"] = build_revised_itinerary(gmail, a)
                if a["revised_pdf"]:
                    revised_drafts += 1
            email_disruptions(send_gmail, sender, new_alerts)
            # Record BOTH the message_id (exact re-fetch dedup) and the booking-level
            # key (collapses an airline's re-sends for the same booking) so neither
            # the same email nor a fresh re-send of it re-alerts next poll.
            for a in new_alerts:
                dlog["alerted"].append({"message_id": a["id"], "key": a.get("dedup_key") or ""})
            save_disruption_log(dlog)
            disruption_alerts = len(new_alerts)
    except Exception as e:
        print(json.dumps({"disruption_watch_error": str(e)[:120]}))

    # ── manual itinerary form ────────────────────────────────────────────────
    # A person types a ticket that no portal e-mail covers into the "Manual itinerary" Google Sheet and chooses
    # BUILD NOW; the runner reads the sheet (like it reads the inbox), builds the SAME PDF through the SAME QC
    # gate, and e-mails it to that person — never to the client. INERT until MANUAL_SHEET_ID is set. PII stays in
    # the Workspace sheet and the e-mail: the log below carries COUNTS only. Fully wrapped: a failure here
    # must never break the inbox run.
    manual = {"built": 0, "rejected": 0, "errors": 0}
    try:
        if _env("MANUAL_SHEET_ID"):
            manual = process_manual_sheet(drive, send_gmail, sender, revision_log)
            save_revision_log(revision_log)
            _f = process_manual_form(drive, send_gmail, sender, revision_log)
            save_revision_log(revision_log)
            manual = {k: manual[k] + _f[k] for k in manual}
    except Exception as e:
        manual = {"built": 0, "rejected": 0, "errors": 1}
        # Class + HTTP status + Google's error reason/message only: a Google API error body names
        # the project / API / scope, never sheet cells, so this is safe in a public log.
        _info = {"manual_form_error": type(e).__name__}
        _resp = getattr(e, "resp", None)
        if _resp is not None:
            _info["http_status"] = getattr(_resp, "status", None)
        try:
            _err = json.loads(e.content.decode("utf-8")).get("error", {})
            _info["reason"] = (_err.get("status") or "")[:40]
            _info["message"] = (_err.get("message") or "")[:200]
        except Exception:
            pass
        print(json.dumps(_info))

    # PUBLIC-SAFE LOG: print COUNTS only — never PNRs, passenger names, Drive
    # links, message ids, subjects, or tracebacks (Action logs are world-readable
    # on a public repo). Per-portal tallies + generic flag reasons are enough to
    # monitor; the actual confirmations are delivered privately by email.
    by_portal = {}
    for c in created:
        by_portal[c["portal"]] = by_portal.get(c["portal"], 0) + 1
    summary = {
        "created_total": len(created),
        "created_by_portal": by_portal,
        "skipped": len(skipped),
        "flagged_total": len(flagged),
        "flagged_reasons": sorted({(f.get("reason") or "").split(":")[0] for f in flagged}),
        "disruption_alerts": disruption_alerts,
        "revised_drafts": revised_drafts,
        "pivot_os_sync": pivot_os,
        "manual_form": manual,
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    import sys
    if "--backfill-pivot-os" in sys.argv:
        backfill_pivot_os()          # one-off: re-send all processed bookings
    else:
        main()
