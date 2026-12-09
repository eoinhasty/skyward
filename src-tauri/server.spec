# PyInstaller spec: the launcher's server as a folder with its own Python, for the app to start
# (src-tauri/target/server/skyward-server/skyward-server.exe). Build from the repository folder:
#   npm run server
# Only files git tracks go in (never a local game file). js/testing.js too, so the self-test can run on the bundle
# (python tests/selftest.py --bundle): the server only serves it in a test run. A console program: the app
# starts it with no window and reads its output; the launcher's own subprocesses run it with -m (skyward/frozen.py).
import importlib.util
import os
import subprocess

from PyInstaller.utils.hooks import collect_submodules

# PyInstaller only warns about a missing library, and the bundle would then fail on a new PC (the first start
# builds the art: fontTools for the fonts, Pillow and numpy for the images)
missing = [m for m in ("fontTools", "PIL", "numpy") if importlib.util.find_spec(m) is None]
if missing:
    raise SystemExit("server.spec: install requirements.txt first (missing %s)" % ", ".join(missing))

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))  # noqa: F821 (PyInstaller sets SPECPATH)
tracked = subprocess.run(
    ["git", "ls-files", "skyward/launcher"], cwd=ROOT, capture_output=True, text=True, check=True
).stdout.splitlines()
datas = [(os.path.join(ROOT, f), os.path.dirname(f)) for f in tracked if not f.endswith(".py")]

a = Analysis(  # noqa: F821
    [os.path.join(ROOT, "skyward", "frozen.py")],
    pathex=[ROOT],
    datas=datas,
    hiddenimports=collect_submodules("skyward"),  # run by name (runpy), so analysis can't see them
    excludes=["pytest", "IPython", "matplotlib", "scipy", "pandas"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="skyward-server",
    console=True,
    icon=os.path.join(SPECPATH, "icons", "icon.ico"),  # noqa: F821
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="skyward-server", upx=False)  # noqa: F821
