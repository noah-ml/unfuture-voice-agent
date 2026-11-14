"""Builds the package for the Mac: all project files (as in git) + optionally the .env with the API keys.

Not included on purpose: .venv (Windows-only; the Mac builds its own on first start), .git, caches,
data/ and scripts/results/ (runtime output).

Run:  .venv\\Scripts\\python scripts\\make_mac_zip.py [--with-env]
Output: Desktop\\unfuture_voice_agent_mac_<version>[_mit_Keys].zip (older packages are removed)
"""
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.config import APP_VERSION  # noqa: E402

with_env = "--with-env" in sys.argv
desktop = ROOT.parent
for old in desktop.glob("unfuture_voice_agent_mac*.zip"):
    old.unlink()
target = desktop / f"unfuture_voice_agent_mac_{APP_VERSION}{'_mit_Keys' if with_env else ''}.zip"

files = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=True).stdout.split()
if with_env:
    files.append(".env")
with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
    for rel in files:
        data = (ROOT / rel).read_bytes()
        if rel.endswith(".sh") or rel == ".env":
            data = data.replace(b"\r\n", b"\n")
        info = zipfile.ZipInfo(f"unfuture_voice_agent/{rel}")
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = (0o755 if rel.endswith(".sh") else 0o600 if rel == ".env" else 0o644) << 16
        z.writestr(info, data)

check = zipfile.ZipFile(target)
assert check.testzip() is None
names = check.namelist()
print(f"{target.name}: {len(names)} files, .env included: {'unfuture_voice_agent/.env' in names}")
