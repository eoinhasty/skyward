r"""Launcher self-test: every page and the main flows, in hidden Edge, against a test server.

Run:  python tests/selftest.py          (about 10 s; Windows with Edge and this PC's saves)
      python tests/selftest.py --app    the same inside the Skyward app's own window (src-tauri, built first
                                        with cargo build), hidden, driven over DevTools on port 9339
      python tests/selftest.py --bundle the same, with the app's bundled server (npm run server) in place of
                                        Python and the repository's code
      python tests/selftest.py --installed  the same with the installed app, as a user runs it

Starts the launcher on port 47399 with --no-window --dry-launch (never the real port 47321, never the game,
never the real save folder or settings), opens the launcher once in headless Edge with #selftest, which
visits every page and runs each flow (boot.js), checks the report, then stops the server through /api/quit.
Exit code 0 when everything passes. The git pre-merge-commit hook runs this before work lands on main."""

import html
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 47399
BASE = "http://127.0.0.1:%d/" % PORT
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
BUNDLE = "--bundle" in sys.argv
INSTALLED = "--installed" in sys.argv
APP = "--app" in sys.argv or BUNDLE or INSTALLED
BUNDLE_EXE = os.path.join(ROOT, "src-tauri", "target", "server", "skyward-server", "skyward-server.exe")
INSTALLED_EXE = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Skyward", "skyward.exe")
DEVTOOLS = 9339


def app_exe():
    """The newest build of the app (release or debug), or None. With --installed, the installed copy."""
    if INSTALLED:
        return INSTALLED_EXE if os.path.isfile(INSTALLED_EXE) else None
    builds = [os.path.join(ROOT, "src-tauri", "target", b, "skyward.exe") for b in ("release", "debug")]
    builds = [b for b in builds if os.path.isfile(b)]
    return max(builds, key=os.path.getmtime) if builds else None


# ------------------------------------------------------------------ the browser
def page_report(hash_, attr, profile):
    """Load BASE#hash_ headless and return the JSON the page wrote to body[data-<attr>], or None."""
    cmd = [
        EDGE,
        "--headless=new",
        "--mute-audio",
        "--use-angle=swiftshader",
        "--enable-unsafe-swiftshader",
        "--window-size=1600,900",
        "--virtual-time-budget=60000",
        "--user-data-dir=" + profile,
        "--dump-dom",
        BASE + "#" + hash_,
    ]
    dom = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180).stdout
    m = re.search(r'data-%s="([^"]*)"' % re.escape(attr), dom)
    return json.loads(html.unescape(m.group(1))) if m else None


def app_report(hash_, attr, seconds=180):
    """The same in the app's hidden window: load BASE#hash_ there and wait for body[data-<attr>]."""
    from cdp import Page

    page = Page(DEVTOOLS)
    try:
        page.evaluate("location.hash = %s; location.reload()" % json.dumps(hash_))
        end = time.time() + seconds
        while time.time() < end:
            time.sleep(1)
            try:
                found = page.evaluate("document.body && document.body.dataset[%s] || null" % json.dumps(attr))
            except RuntimeError:  # between pages
                continue
            if found:
                return json.loads(found)
        return None
    finally:
        page.close()


# ------------------------------------------------------------------ what each test expects
def check_loaded(r):
    problems = ["font missing: %s" % f for f, ok in r["fonts"].items() if not ok]
    problems += ["sound %s: %s" % (n, s) for n, s in r["audio"].items() if s != "ok"]
    if r["state"] and r["state"]["errors"]:
        problems += ["server step failed: %s" % e.get("step") for e in r["state"]["errors"]]
    return problems


def check_page(wide):
    return ["wider than the window: %s" % p for p in wide]


def check_restore(r):
    if r is None:
        return ["the restore test wrote no report"]
    problems = []
    if not r["title"].startswith("Restore"):
        problems.append("confirm box title was %r" % r["title"])
    if r["page"] != "continue":
        problems.append("ended on page %r, not Home" % r["page"])
    if not r["buttons"]:
        problems.append("no restore buttons in the vault")
    if "active" not in r["mods"]:
        problems.append("Home shows no mod count")
    if not r["mo2"]:
        problems.append("no Open Mod Organizer button")
    return problems


def check_tip(r):
    if r is None:
        return ["the tooltip test wrote no report"]
    problems = []
    if not r["shown"]:
        problems.append("the launcher tooltip did not show")
    if r["titlesLeft"] or r["svgTitlesLeft"]:
        problems.append("native titles left: %d html, %d svg" % (r["titlesLeft"], r["svgTitlesLeft"]))
    return problems


def check_updates(r):
    if r is None:
        return ["the mod updates test wrote no report"]
    want = {"rows": 4, "one": 3, "disabled": 3, "elsewhere": 1, "all": 1, "flags": 1, "action": 1, "notice": 1}
    return ["%s: %s, expected %s" % (k, r.get(k), v) for k, v in want.items() if r.get(k) != v]


def check_settings(r):
    if r is None:
        return ["the settings test wrote no report"]
    missing = [k for k in r["shown"] if k not in r["stored"]]
    return ["setting shown but not stored: %s" % k for k in missing]


def results(r):
    """[(test name, [problems])] from the page's #selftest report."""
    if r is None:
        return [("the launcher", ["the page wrote no report"])]
    out = [("fonts, sounds and loading", check_loaded(r["check"]))]
    out += [("page " + p, check_page(wide)) for p, wide in r["pages"].items()]
    out += [("tooltips", check_tip(r["tip"])), ("settings", check_settings(r["settings"]))]
    out += [("mod update buttons", check_updates(r.get("updates")))]
    out += [("restore from the vault", check_restore(r["restore"]))]
    out += [("no script errors", ["script error: %s" % e for e in r["errors"]])]
    return out


# ------------------------------------------------------------------ the server
def wait_for_server(seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        try:
            urllib.request.urlopen(BASE, timeout=2).close()
            return True
        except OSError:
            time.sleep(0.5)
    return False


def wait_for_load(seconds=120):
    """Wait until the server has read the saves. Headless Edge runs on virtual time, which races ahead between
    the page's polls, so its own waits can run out long before a slow load finishes."""
    end = time.time() + seconds
    while time.time() < end:
        try:
            with urllib.request.urlopen(BASE + "api/state", timeout=5) as r:
                if not json.load(r).get("busy"):
                    return True
        except (OSError, ValueError):
            pass
        time.sleep(0.5)
    return False


def port_in_use():
    try:
        urllib.request.urlopen(BASE, timeout=1).close()
        return True
    except OSError:
        return False


def start_server(log):
    """A test launcher on PORT: no window, never the game, the real saves only read. With --app, the app runs it,
    in a window that's never shown."""
    if APP:
        env = dict(os.environ, SKYWARD_ROOT=ROOT, SKYWARD_PYTHON=sys.executable)
        if INSTALLED:  # as a user runs it: its own bundled server, nothing from the repository
            env = {k: v for k, v in os.environ.items() if not k.startswith("SKYWARD_")}
        elif BUNDLE:
            env["SKYWARD_SERVER"] = BUNDLE_EXE
        return subprocess.Popen(
            [app_exe(), "--hidden", "--port=%d" % PORT, "--dry-launch", "--devtools-port=%d" % DEVTOOLS],
            stdout=log,
            stderr=subprocess.STDOUT,
            env=env,
        )
    return subprocess.Popen(
        [sys.executable, "-E", "-s", "-m", "skyward.launcher", "--port=%d" % PORT, "--no-window", "--dry-launch"],
        stdout=log,
        stderr=subprocess.STDOUT,
        cwd=ROOT,  # -m finds the package from here
    )


def stop_server(server):
    try:
        urllib.request.urlopen(urllib.request.Request(BASE + "api/quit", data=b"{}", method="POST"), timeout=5)
    except OSError:
        pass
    try:
        server.wait(10)
    except subprocess.TimeoutExpired:
        server.kill()


def main():
    if APP and not app_exe():
        print("selftest: the app isn't " + ("installed" if INSTALLED else "built (cargo build in src-tauri)"))
        return 1
    if BUNDLE and not os.path.isfile(BUNDLE_EXE):
        print("selftest: the server isn't bundled (npm run server)")
        return 1
    if not APP and not os.path.exists(EDGE):
        print("selftest: Edge not found, skipped")
        return 0
    if port_in_use():
        print("selftest: something is already on port %d; stop it first" % PORT)
        return 1
    work = tempfile.mkdtemp(prefix="skyward-selftest-")
    log = open(os.path.join(work, "server.log"), "w")
    server = start_server(log)
    failed = 0
    try:
        if not wait_for_server():
            print("selftest: the server did not start; see " + log.name)
            return 1
        start = time.time()
        if not wait_for_load():
            print("selftest: the server did not finish loading; see " + log.name)
            return 1

        if APP:
            tests = results(app_report("continue/selftest", "selftest"))
        else:
            tests = results(page_report("continue/selftest", "selftest", os.path.join(work, "edge")))
        for name, problems in tests:
            print("%s  %s" % ("PASS" if not problems else "FAIL", name))
            for p in problems:
                print("        " + p)
            failed += bool(problems)
        print("%d of %d passed in %.0f s" % (len(tests) - failed, len(tests), time.time() - start))
    finally:
        stop_server(server)
        log.close()
    if "Traceback" in open(log.name, encoding="utf-8", errors="replace").read():
        print("FAIL  the server logged an error; see " + log.name)
        failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
