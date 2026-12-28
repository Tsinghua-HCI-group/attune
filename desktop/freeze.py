from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
subprocess.run([
    sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--name", "attune-server",
    "--specpath", str(root / "build"), "--paths", str(root),
    "--add-data", f"{root / 'static'}:static", "--collect-data", "mediapipe",
    "--exclude-module", "jax", "--exclude-module", "jaxlib",
    "--exclude-module", "pytest", "--exclude-module", "tkinter",
    "desktop/server.py",
], cwd=root, check=True)
