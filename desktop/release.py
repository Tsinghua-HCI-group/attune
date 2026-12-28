"""Test the packaged UI in an isolated profile before creating a portable archive."""
from pathlib import Path
import shutil
import subprocess
import sys
import os
import matplotlib

root = Path(__file__).resolve().parents[1]
mac = sys.platform == "darwin"
folder = root / "dist" / ("Attune-darwin-arm64" if mac else "Attune-win32-x64")
exe = folder / ("Attune.app/Contents/MacOS/Attune" if mac else "Attune.exe")
sample = Path(matplotlib.get_data_path()) / "sample_data" / "grace_hopper.jpg"
result = subprocess.run([str(exe), "--attune-smoke-test"], cwd=folder, timeout=240,
                        env={**os.environ, "ATTUNE_TEST_IMAGE": str(sample)},
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
print(result.stdout.decode(errors="replace"))
if result.returncode or (mac and b"PASS: float" not in result.stdout):
    raise SystemExit("Packaged desktop smoke test failed")
shutil.copyfile(root / "desktop" / "START.txt", folder / "START.txt")
archive = folder.parent / ("Attune-Mac-Apple-Silicon" if mac else "Attune-Windows-x64")
if mac:
    subprocess.run(["ditto", "-c", "-k", "--keepParent", str(folder), str(archive) + ".zip"], check=True)
else:
    shutil.make_archive(str(archive), "zip", folder.parent, folder.name)
print(archive.with_suffix(".zip"))
