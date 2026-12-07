"""Cliente mínimo de Google Workspace (Drive/Docs/Gmail) por OAuth refresh.

Reutiliza las credenciales que ya guardan los servidores mcp-google-* en
~/.config/mcp-google-<servicio>/credentials.json. No imprime secretos.
"""
import base64
import json
import mimetypes
import os
import time
import urllib.parse
import urllib.request
from email.message import EmailMessage

CONF = os.path.expanduser("~/.config")
CREDS = {
    "gmail": os.path.join(CONF, "mcp-google-gmail", "credentials.json"),
    "drive": os.path.join(CONF, "mcp-google-drive", "credentials.json"),
    "docs": os.path.join(CONF, "mcp-google-docs", "credentials.json"),
}


def _load(service):
    with open(CREDS[service], encoding="utf-8") as f:
        return json.load(f)


def token(service="drive"):
    c = _load(service)
    data = urllib.parse.urlencode({
        "client_id": c["client_id"],
        "client_secret": c["client_secret"],
        "refresh_token": c["refresh_token"],
        "grant_type": "refresh_token",
    }).encode()
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)["access_token"]


def _json(url, tok, method="GET", data=None, ctype="application/json"):
    headers = {"Authorization": "Bearer " + tok}
    if data is not None:
        headers["Content-Type"] = ctype
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=120) as r:
        raw = r.read().decode("utf-8", "replace")
    return json.loads(raw) if raw.strip() else {}


def account():
    return _json(
        "https://www.googleapis.com/drive/v3/about?fields=user(displayName,emailAddress)",
        token("drive"),
    ).get("user")


def upload_bytes(content, name, media_mime, target_mime=None):
    """Sube bytes a Drive. Si target_mime es un tipo de Google, convierte."""
    tok = token("drive")
    target_mime = target_mime or media_mime
    boundary = "pp" + str(int(time.time() * 1000))
    meta = json.dumps({"name": name, "mimeType": target_mime}).encode()
    head = (
        f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
    ).encode() + meta + b"\r\n"
    head += (f"--{boundary}\r\nContent-Type: {media_mime}\r\n\r\n").encode()
    tail = (f"\r\n--{boundary}--").encode()
    body = head + content + tail
    url = (
        "https://www.googleapis.com/upload/drive/v3/files"
        "?uploadType=multipart&fields=id,name,mimeType,webViewLink"
    )
    return _json(url, tok, "POST", body, f"multipart/related; boundary={boundary}")


def create_google_doc(markdown, name):
    return upload_bytes(
        markdown.encode("utf-8"), name, "text/markdown",
        "application/vnd.google-apps.document",
    )


def upload_file(path, name, mime):
    with open(path, "rb") as f:
        return upload_bytes(f.read(), name, mime)


def create_draft(subject, body_text, to="", attachment_path=None, attachment_name=None):
    """Crea un borrador de Gmail (no envía nada)."""
    tok = token("gmail")
    msg = EmailMessage()
    msg["Subject"] = subject
    if to:
        msg["To"] = to
    msg.set_content(body_text)
    if attachment_path and os.path.isfile(attachment_path):
        with open(attachment_path, "rb") as f:
            data = f.read()
        ctype, _ = mimetypes.guess_type(attachment_name or attachment_path)
        maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
        msg.add_attachment(
            data, maintype=maintype, subtype=subtype,
            filename=attachment_name or os.path.basename(attachment_path),
        )
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    payload = json.dumps({"message": {"raw": raw}}).encode()
    return _json(
        "https://gmail.googleapis.com/gmail/v1/users/me/drafts",
        tok, "POST", payload,
    )
