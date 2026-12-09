r"""README screenshots: the demo (--demo, nothing from your game or saves) in headless Edge.

Run:  python tests/screenshots.py [page ...]     (default: continue progress atlas vault)

Starts the launcher on the test port with --demo --no-window, takes each page at the 1440 x 880 the layout is
designed for, saves docs/screenshots/<page>.jpg, then stops the server through /api/quit."""

import io
import os
import subprocess
import sys
import tempfile
import urllib.request

from selftest import BASE, EDGE, PORT, ROOT, wait_for_server

OUT = os.path.join(ROOT, "docs", "screenshots")
PAGES = ["continue", "progress", "atlas", "vault"]


def shot(page, profile):
    """PNG bytes of BASE#page, or None."""
    png = os.path.join(profile, page + ".png")
    subprocess.run(
        [
            EDGE,
            "--headless=new",
            "--mute-audio",
            "--use-angle=swiftshader",
            "--enable-unsafe-swiftshader",
            "--hide-scrollbars",
            "--window-size=1440,880",
            "--virtual-time-budget=9000",
            "--user-data-dir=" + os.path.join(profile, "edge"),
            "--screenshot=" + png,
            BASE + "#" + page,
        ],
        capture_output=True,
        timeout=120,
    )
    return open(png, "rb").read() if os.path.exists(png) else None


def main(pages):
    from PIL import Image

    try:
        urllib.request.urlopen(BASE, timeout=1).close()
        print("screenshots: something is already on port %d; stop it first" % PORT)
        return 1
    except OSError:
        pass
    work = tempfile.mkdtemp(prefix="skyward-shots-")
    server = subprocess.Popen(
        [sys.executable, "-E", "-s", "-m", "skyward.launcher", "--port=%d" % PORT, "--no-window", "--demo"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=ROOT,
    )
    failed = 0
    try:
        if not wait_for_server():
            print("screenshots: the server did not start")
            return 1
        os.makedirs(OUT, exist_ok=True)
        for page in pages:
            data = shot(page, work)
            if not data:
                print("FAIL  " + page)
                failed += 1
                continue
            path = os.path.join(OUT, page + ".jpg")
            Image.open(io.BytesIO(data)).convert("RGB").save(path, "JPEG", quality=86, optimize=True)
            print("saved " + os.path.relpath(path, ROOT))
    finally:
        try:
            req = urllib.request.Request(BASE + "api/quit", data=b"{}", headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=5).close()
        except OSError:
            pass
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.kill()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or PAGES))
