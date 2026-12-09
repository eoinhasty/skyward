"""Is there a newer Skyward? The latest release on GitHub, asked at most once a day in the background; the answer
is kept in %APPDATA%\\Skyward\\release.json and shown as a notice under the menu (state "app_update"). Turned off
in Settings, and never asked in a test run (--dry-launch), in the demo or while REPO is unset."""

import os
import re
import sys
import threading
import time

from .. import REPO, __version__, paths, web
from .appstate import set_state
from .server_data import log

CACHE = paths.data_file("release.json")
EVERY = 20 * 3600
asking = [False]


def version_tuple(v):
    """ "v0.10.2" -> (0, 10, 2); None when it isn't a plain version."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", (v or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def newer(release, current=__version__):
    """The notice for a release newer than this one -> {"version", "url"}, else None."""
    if not release:
        return None
    v, cur = version_tuple(release.get("version")), version_tuple(current)
    url = release.get("url") or ""
    if not v or not cur or v <= cur or not url.startswith("https://github.com/"):
        return None
    return {"version": "%d.%d.%d" % v, "url": url}


def fetch():
    """The latest release on GitHub -> {"version", "url"}. Asks with a plain client name and nothing else."""
    data = web.get_json(
        "https://api.github.com/repos/%s/releases/latest" % REPO,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "Skyward/" + __version__},
        timeout=15,
    )
    return {"version": data.get("tag_name"), "url": data.get("html_url")}


def check_now():
    """Asked for in About: GitHub at once, whatever the setting -> {"ok", "current", "latest", "update"} or
    {"ok": False, "error"}. A test run never asks: it answers that this version is the newest."""
    if not REPO:
        return {"ok": False, "error": "This copy of Skyward has no project page to ask."}
    if "--dry-launch" in sys.argv:
        return {"ok": True, "current": __version__, "latest": __version__, "update": None, "dry": True}
    try:
        release = fetch()
    except Exception as e:
        log("could not ask GitHub for a newer Skyward: %s" % e)
        return {"ok": False, "error": "GitHub didn't answer. Are you online?"}
    os.makedirs(paths.DATA, exist_ok=True)
    paths.write_json(CACHE, {"at": time.time(), "release": release})
    update = newer(release)
    set_state(app_update=update)
    v = version_tuple(release.get("version"))
    return {"ok": True, "current": __version__, "latest": "%d.%d.%d" % v if v else None, "update": update}


def check_later(enabled=True):
    """Show the cached answer at once; ask GitHub again in the background when it is more than EVERY old."""
    if not enabled or not REPO or "--dry-launch" in sys.argv or "--demo" in sys.argv:
        set_state(app_update=None)
        return
    cached = paths.read_json(CACHE, {}) or {}
    set_state(app_update=newer(cached.get("release")))
    if time.time() - cached.get("at", 0) < EVERY or asking[0]:
        return

    def work():
        asking[0] = True
        try:
            release = fetch()
            os.makedirs(paths.DATA, exist_ok=True)
            paths.write_json(CACHE, {"at": time.time(), "release": release})
            set_state(app_update=newer(release))
        except Exception as e:  # offline, or GitHub busy: try again next time
            log("could not ask GitHub for a newer Skyward: %s" % e)
        finally:
            asking[0] = False

    threading.Thread(target=work, daemon=True).start()
