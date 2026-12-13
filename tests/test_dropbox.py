"""Test Dropbox en lecture seule : vérifie que GitHub Actions peut se connecter
à Dropbox avec les secrets du dépôt et lister le dossier Classico.
Ne modifie, ne télécharge et ne supprime rien.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts", "lib"))
import dropbox_client as dbx  # noqa: E402

FOLDER = os.environ.get("DROPBOX_FOLDER", "/Classico")

token = dbx.access_token()
print("OK : connexion à Dropbox (refresh token accepté)")

entries = dbx.list_folder(token, FOLDER)
print(f"OK : {len(entries)} élément(s) dans {FOLDER}")
for e in sorted(entries, key=lambda x: x["name"].lower()):
    kind = "dossier" if e[".tag"] == "folder" else "fichier"
    print(f"   - [{kind}] {e['name']}")

print("RÉSULTAT : DROPBOX ACCESSIBLE DEPUIS GITHUB ACTIONS")
