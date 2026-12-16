"""Petit client Dropbox pour GitHub Actions (bibliothèque standard uniquement)."""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN_URL = "https://api.dropbox.com/oauth2/token"
API = "https://api.dropboxapi.com/2"
CONTENT = "https://content.dropboxapi.com/2"

def _env(name):
    value = os.environ.get(name, "").strip()
    if not value:
        sys.exit(f"ÉCHEC : variable {name} absente.")
    return value

def access_token():
    fields = {
        "grant_type": "refresh_token",
        "refresh_token": _env("DROPBOX_REFRESH_TOKEN"),
        "client_id": _env("DROPBOX_APP_KEY"),
    }
    secret = os.environ.get("DROPBOX_APP_SECRET", "").strip()
    if secret:
        fields["client_secret"] = secret
    data = urllib.parse.urlencode(fields).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(TOKEN_URL, data=data), timeout=30) as r:
            token = json.load(r)["access_token"]
    except urllib.error.HTTPError as e:
        sys.exit(f"ÉCHEC : Dropbox refuse le refresh token (HTTP {e.code}) : {e.read().decode()[:300]}")
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::add-mask::{token}")
    return token

def api(token, endpoint, payload):
    req = urllib.request.Request(
        f"{API}/{endpoint}", data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"ÉCHEC : {endpoint} (HTTP {e.code}) : {e.read().decode()[:300]}")

def list_folder(token, path):
    res = api(token, "files/list_folder", {"path": path, "recursive": False})
    entries = res["entries"]
    while res.get("has_more"):
        res = api(token, "files/list_folder/continue", {"cursor": res["cursor"]})
        entries += res["entries"]
    return entries

def download(token, path, dest):
    req = urllib.request.Request(
        f"{CONTENT}/files/download",
        headers={"Authorization": f"Bearer {token}", "Dropbox-API-Arg": json.dumps({"path": path}, ensure_ascii=True)},
        method="POST")
    with urllib.request.urlopen(req, timeout=600) as r, open(dest, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    return dest

def upload(token, local_path, remote_path, mode="add"):
    data = Path(local_path).read_bytes()
    args = {"path": remote_path, "mode": mode, "autorename": False}
    if mode == "add":
        args["strict_conflict"] = True

    # Retry only transient network/server failures. Never mask permanent Dropbox errors.
    for attempt in range(5):
        req = urllib.request.Request(
            f"{CONTENT}/files/upload", data=data, method="POST",
            headers={"Authorization": f"Bearer {token}",
                     "Content-Type": "application/octet-stream",
                     "Dropbox-API-Arg": json.dumps(args, ensure_ascii=True)})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                result = json.load(r)
            if result.get("size") != len(data):
                raise RuntimeError(
                    f"Dropbox a confirmé une taille inattendue pour {remote_path}: "
                    f"{result.get('size')} au lieu de {len(data)} octets.")
            print(f"UPLOAD CONFIRMÉ : {remote_path} ({len(data)} octets)")
            return result
        except urllib.error.HTTPError as e:
            transient = e.code == 429 or 500 <= e.code <= 599
            detail = e.read().decode(errors="replace")[:300]
            if not transient or attempt == 4:
                raise RuntimeError(
                    f"Échec définitif du téléversement Dropbox (HTTP {e.code}) "
                    f"pour {remote_path}: {detail}") from e
            retry_after = e.headers.get("Retry-After")
            delay = min(60, int(retry_after)) if retry_after and retry_after.isdigit() else 2 ** attempt
            print(f"Dropbox temporairement indisponible (HTTP {e.code}); nouvel essai dans {delay}s.")
            time.sleep(delay)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if attempt == 4:
                raise RuntimeError(
                    f"Connexion Dropbox toujours indisponible après 5 essais pour {remote_path}: {e}") from e
            delay = 2 ** attempt
            print(f"Connexion Dropbox interrompue; nouvel essai dans {delay}s.")
            time.sleep(delay)

    raise RuntimeError(f"Échec du téléversement Dropbox pour {remote_path}.")
