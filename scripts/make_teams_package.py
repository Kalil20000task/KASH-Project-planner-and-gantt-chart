"""Build the Teams app package (zip) with your bot id filled in.

    python -m scripts.make_teams_package

Needs MS_BOT_APP_ID in .env (from the Azure Bot / Teams Developer Portal). Output: addins/teams/kash-teams.zip,
which you upload in Teams: Apps > Manage your apps > Upload an app > Upload a custom app.
"""
import json
import re
import sys
import zipfile

from core import config

src = config.BASE_DIR / "addins" / "teams"
bot = config.MS_BOT_APP_ID
if not re.fullmatch(r"[0-9a-fA-F-]{36}", bot or ""):
    sys.exit("MS_BOT_APP_ID missing or not a GUID in .env")
manifest = (src / "manifest.json").read_text(encoding="utf-8").replace("{{MS_BOT_APP_ID}}", bot)
json.loads(manifest)  # validate JSON
out = src / "kash-teams.zip"
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("manifest.json", manifest)
    z.write(src / "color.png", "color.png")
    z.write(src / "outline.png", "outline.png")
print("Created", out)
