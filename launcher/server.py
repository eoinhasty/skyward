r"""Skyrim launcher: a local web app in a frameless Edge window (desktop shortcut "Play Skyrim").

Run:  pythonw -I launcher\server.py [--no-window] [--dry-launch] [--port=N] [--prewarm]   (--dry-launch: never start the game, use settings.dry.json, skip the file-cache prewarm unless --prewarm)
Serves this folder on http://127.0.0.1:47321 and a small JSON API backed by the save tools:
  GET  /api/state      everything loaded so far (character, progress, chronicle, preflight, journal, backups)
  GET  /api/thumb.png  the newest save's own screenshot (the one the in-game load menu shows)
  POST /api/launch     start Skyrim through MO2 (SKSE, Default profile); {"force": true} skips the warning gate
  POST /api/reload     re-read the newest save and run the checks again
  POST /api/backup     back up new saves now
  POST /api/open       {"what": "backups" | "diary" | "saves"} opens it in Explorer
  POST /api/ping       heartbeat; the server exits ~8 s after the window stops pinging
  POST /api/quit       close the window and the server
  POST /api/hide       close the window but keep watching the game (after a launch)
  GET  /api/shot?n=NAME&w=PX   one of your screenshots, scaled (thumbnails cached in saves_report/thumbs)
  GET  /api/settings   the launcher settings (settings.json next to this file, defaults filled in)
  POST /api/settings   {"key": value, ...} changes some of them; {"reset": true} restores the defaults
Second start while one runs: just opens another window on the running server."""

import datetime
import json
import os
import subprocess
import sys
import threading
import time
import traceback
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
sys.path.insert(0, HERE)  # server_data (python -I leaves the script's own folder off the path)
if sys.stdout is None or sys.stderr is None:  # pythonw: no console
    sys.stdout = sys.stderr = open(os.devnull, "w")

import paths  # noqa: E402  (first: it puts the tools subfolders on the path)

import crash_report  # noqa: E402
import ess  # noqa: E402
import perk_trees  # noqa: E402
import save_atlas  # noqa: E402
import save_backup  # noqa: E402
import save_changes as sc  # noqa: E402
import save_plan  # noqa: E402
import save_report as sr  # noqa: E402
import skydata  # noqa: E402
from server_data import (  # noqa: E402
    PRIORITY_FILE,
    PROFILE,
    build_backups,
    build_character,
    build_chronicle,
    build_journal,
    build_progress,
    log,
    priorities,
    session_base,
    shot_image,
    thumb_png,
)

PORT = 47321
for _a in sys.argv:  # --port=N: a second instance (tests) beside a launcher that is already open
    if _a.startswith("--port="):
        PORT = int(_a.split("=", 1)[1])
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

state = {
    "stage": "starting",
    "busy": True,
    "character": None,
    "progress": None,
    "chronicle": None,
    "journal": None,
    "preflight": {"running": False, "results": [], "counts": None},
    "backups": None,
    "atlas": None,
    "recap": None,
    "modlist": None,
    "watching": False,
    "game_running": False,
    "errors": [],
    "checks_at": None,
}
lock = threading.Lock()
cache = {"thumb": None}
last_ping = [time.time()]
edge_proc = [None]
last_game_check = [0.0]

# Launcher settings. The page reads and writes them through /api/settings; the server uses the ones that
# change what it does (checks, backups, launch gate). Unknown keys and out-of-range values are dropped.
SETTINGS_FILE = os.path.join(
    HERE, "settings.dry.json" if "--dry-launch" in sys.argv else "settings.json"
)  # tests never touch the real one
DEFAULTS = {
    "music": True,
    "music_volume": 45,
    "sfx": True,
    "sfx_volume": 80,  # sound
    "intro": True,
    "smoke": True,
    "backdrop": "changing",
    "brightness": 82,  # look
    "warn_gate": True,
    "close_after_launch": True,  # launching
    "check_updates": True,
    "keep_days": 14,  # checks and the vault
    "watch": True,
    "recap": True,  # while you play
}
CHOICES = {"backdrop": ["changing", "fixed"], "keep_days": [7, 14, 30, 60, 90]}
RANGES = {"music_volume": (0, 100), "sfx_volume": (0, 100), "brightness": (40, 120)}


def clean_settings(d):
    out = {}
    for k, v in (d or {}).items():
        if k not in DEFAULTS:
            continue
        default = DEFAULTS[k]
        if isinstance(default, bool):
            if isinstance(v, bool):
                out[k] = v
        elif k in CHOICES:
            if v in CHOICES[k]:
                out[k] = v
        elif k in RANGES and isinstance(v, (int, float)) and not isinstance(v, bool):
            lo, hi = RANGES[k]
            out[k] = int(max(lo, min(hi, round(v))))
    return out


def load_settings():
    saved = paths.read_json(SETTINGS_FILE, {})
    return dict(DEFAULTS, **(clean_settings(saved) if isinstance(saved, dict) else {}))


def save_settings(changes, reset=False):
    cur = dict(DEFAULTS) if reset else load_settings()
    cur.update(clean_settings(changes))
    paths.write_json(SETTINGS_FILE, cur, indent=2)
    apply_settings(cur)
    return cur


def apply_settings(cfg):
    save_backup.KEEP_DAYS = cfg["keep_days"]


# ------------------------------------------------------------------------------------------- worker
def set_state(**kw):
    with lock:
        state.update(kw)


def step(name, fn):
    set_state(stage=name)
    try:
        return fn()
    except Exception:
        err = traceback.format_exc()
        log("%s failed:\n%s" % (name, err))
        with lock:
            state["errors"].append({"step": name, "error": err.strip().splitlines()[-1]})
        return None


def build_atlas(s, lo, cur, snaps, loc=None):
    """The atlas, with the places found since the session began. The start is read from its snapshot's
    "places" (stored here from now on), or from that save itself while the game still keeps it."""
    before = None
    if cur and snaps:
        base, _sess = session_base(cur, snaps)
        if base is not cur and base.get("save") != cur.get("save"):
            before = base.get("places")
            if before is None and os.path.exists(os.path.join(ess.SAVES, base["save"])):
                before = os.path.join(ess.SAVES, base["save"])
            before = set(before) if isinstance(before, list) else before
    a = save_atlas.atlas(s, lo, loc=loc, before=before)
    if cur is not None:  # remember what this save had found, for the next session's comparison
        try:
            path = sc.snap_path(sr, s.path)
            snap = sc.load_snapshot(path)
            if snap is not None and snap.get("places") is None:
                snap["places"] = sorted(m["name"] for m in a["markers"] if m["found"])
                sc.save_snapshot(path, snap)
        except Exception:
            log("atlas: could not store places: " + traceback.format_exc())
    return a


def load_all():
    import preflight

    set_state(busy=True, errors=[], game_running=paths.is_running("SkyrimSE.exe"))
    with lock:
        state["preflight"] = {"running": False, "results": [], "counts": None}
    s = step("reading your newest save", lambda: ess.Save(sr.pick_save(None)))
    if s is None:
        set_state(busy=False, stage="done")
        return
    lo = skydata.LoadOrder(s)
    with lock:
        state["preflight"]["running"] = True
    preflight.results = state["preflight"]["results"]  # stream rows as the checks append them

    cfg = load_settings()
    apply_settings(cfg)

    def run_checks():
        counts = preflight.run(fix=True, save_context=(s, lo))  # Nexus updates: in the background, below
        with lock:
            state["preflight"]["counts"] = counts
            state["checks_at"] = datetime.datetime.now().isoformat()

    step("preparing (checks)", run_checks)
    if cfg["check_updates"]:
        step("mod updates", check_updates_later)
    set_state(modlist=step("modlist", build_modlist))
    with lock:
        state["preflight"]["running"] = False
    cache["thumb"] = step("save screenshot", lambda: thumb_png(s))
    cur = step("taking a snapshot", lambda: sc.snapshot_for(sr, s.path, s, lo))
    if cur:
        set_state(character=step("character", lambda: build_character(s, cur)))
        snaps = step("gathering earlier saves", lambda: sc.all_snapshots(sr, cur["char"], lo)) or [cur]
        trees = step("perk trees", lambda: perk_trees.trees(lo))
        set_state(progress=step("progress", lambda: build_progress(cur, snaps, trees)))
        set_state(chronicle=step("chronicle", lambda: build_chronicle(snaps)))
        step("diary", lambda: save_plan.write_diary(sr, snaps))
    set_state(backups=step("backups", build_backups))
    loc = save_plan.Locator(s, lo)
    if cur:
        set_state(journal=step("journal", lambda: build_journal(s, lo, cur, snaps, loc)))
    set_state(atlas=step("atlas", lambda: build_atlas(s, lo, cur, snaps if cur else None, loc)))
    set_state(busy=False, stage="done")


UPDATES_FILE = os.path.join(HERE, "updates.json")  # the last Nexus answer: asked again after UPDATE_EVERY
UPDATE_EVERY = 20 * 3600
updating = [False]


def put_update_row(row, at=None):
    """Put the Nexus row into the checks (replacing an earlier one) and recount."""
    status, check, msg, det = row
    if at:
        msg += " · checked " + datetime.datetime.fromtimestamp(at).strftime("%d %b %H:%M")
    with lock:
        pf = state["preflight"]
        rows = pf["results"]
        old = next((i for i, r in enumerate(rows) if r[1] == "updates"), None)
        if old is None:
            rows.append((status, check, msg, list(det)))
        else:
            rows[old] = (status, check, msg, list(det))
        if pf["counts"] is not None:
            pf["counts"] = {k: sum(1 for r in rows if r[0] == k) for k in ("FAIL", "WARN", "INFO")}


def check_updates_later():
    """Mod updates on Nexus: the cached answer at once, a fresh one in the background at most once a day
    (it takes ~20 s, which the checks no longer wait for)."""
    cached = paths.read_json(UPDATES_FILE, {}) or {}
    if cached.get("row"):
        put_update_row(cached["row"], cached.get("at"))
    if (cached.get("row") and time.time() - cached.get("at", 0) < UPDATE_EVERY) or updating[0]:
        return
    if not cached.get("row"):
        put_update_row(("pending", "updates", "asking Nexus for mod updates...", []))

    def work():
        updating[0] = True
        try:
            import preflight

            row = list(preflight.update_row())
            if row[0] != "INFO" or not row[2].startswith("could not"):
                paths.write_json(UPDATES_FILE, {"at": time.time(), "row": row})
            put_update_row(row, time.time())
        except Exception:
            log("update check: " + traceback.format_exc())
            put_update_row(("INFO", "updates", "could not ask Nexus for updates", []))
        finally:
            updating[0] = False

    threading.Thread(target=work, daemon=True).start()


def build_modlist():
    """Size of the modlist and its newest mod (by when its folder was made), for Home."""
    names = paths.enabled_mods(PROFILE)
    newest, when = None, 0
    for n in names:
        try:
            t = os.stat(os.path.join(paths.MODS, n)).st_ctime  # creation time on Windows
        except OSError:
            continue
        if t > when:
            newest, when = n, t
    return {
        "mods": len(names),
        "newest": newest,
        "newest_at": datetime.datetime.fromtimestamp(when).isoformat(timespec="minutes") if when else None,
    }


def restore_save(name):
    """Copy a save from the vault back into the save folder and make it the newest, so it is the one
    'Continue' and Home pick. The current saves are backed up first; nothing in the save folder is replaced."""
    if game_running():
        return {"ok": False, "error": "Close Skyrim first."}
    vault = save_backup.dest_dir(PROFILE)
    if (
        not name
        or os.path.basename(name) != name
        or not name.lower().endswith(".ess")
        or not os.path.exists(os.path.join(vault, name))
    ):
        return {"ok": False, "error": "That save is not in the vault."}
    if "--dry-launch" in sys.argv:  # tests never change the real save folder
        return {"ok": True, "dry": True}
    src, dst = os.path.join(vault, name), os.path.join(paths.saves_dir(PROFILE), name)
    # Check before backup(), which would copy the save-folder version over the vault's.
    if os.path.exists(dst) and os.path.getsize(dst) != os.path.getsize(src):
        return {
            "ok": False,
            "error": "A different save with that name is already in the save folder, so nothing was changed.",
        }
    save_backup.backup(PROFILE)
    import shutil

    cos_src, cos_dst = os.path.splitext(src)[0] + ".skse", os.path.splitext(dst)[0] + ".skse"
    if not os.path.exists(dst):
        if os.path.exists(cos_src):
            shutil.copy2(cos_src, cos_dst)
        shutil.copy2(src, dst + ".part")  # rename last, so a half-copied save never looks complete
        os.replace(dst + ".part", dst)
    now = time.time()
    for p in (cos_dst, dst):  # the save last, so it is the newest file
        if os.path.exists(p):
            os.utime(p, (now, now))
    log("restored " + name)
    start_loading()
    return {"ok": True}


def start_loading():
    with lock:
        if state.get("_thread") and state["_thread"].is_alive():
            return False
        t = threading.Thread(target=load_all, daemon=True)
        state["_thread"] = t
    t.start()
    return True


# ------------------------------------------------------------------------------------------- actions
def mo2_profile():
    try:
        for line in open(os.path.join(paths.MO2, "ModOrganizer.ini"), encoding="utf-8"):
            if line.startswith("selected_profile="):
                return line.split("=", 1)[1].strip().replace("@ByteArray(", "").rstrip(")")
    except OSError:
        pass
    return None


def launch(force):
    if paths.is_running("SkyrimSE.exe") and "--dry-launch" not in sys.argv:
        return {"ok": False, "error": "Skyrim is already running."}
    with lock:
        counts = state["preflight"]["counts"]
        checked = state["checks_at"]
    if counts is None:
        return {"ok": False, "error": "The checks haven't finished yet."}
    if checked and (datetime.datetime.now() - datetime.datetime.fromisoformat(checked)).total_seconds() > STALE_CHECKS:
        return {"ok": False, "stale": True, "error": "The checks are more than half an hour old."}
    if counts["FAIL"]:
        return {"ok": False, "error": "A check failed - see Preparations."}
    if counts["WARN"] and not force and load_settings()["warn_gate"]:
        return {"ok": False, "confirm": True, "error": "There are warnings. Launch anyway?"}
    if paths.is_running("ModOrganizer.exe") and mo2_profile() != PROFILE:
        return {
            "ok": False,
            "error": "MO2 is open on the '%s' profile - switch it to %s first." % (mo2_profile(), PROFILE),
        }
    if "--dry-launch" in sys.argv:  # testing: everything but starting the game
        log("dry launch (would start Skyrim now)")
        start_watch()
        return {"ok": True, "dry": True, "watch": watch["on"]}
    subprocess.Popen(
        [os.path.join(paths.MO2, "ModOrganizer.exe"), "-p", PROFILE, "moshortcut://:SKSE"],
        cwd=paths.MO2,
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    log("launched Skyrim")
    start_watch()
    return {"ok": True, "watch": watch["on"]}


# ------------------------------------------------------------------------------------------- watching
# After a launch the server stays (windowless) until the game closes: it backs up each new save within a
# minute, and when the game is gone it checks for a crash log written during the session, reloads everything,
# and reopens the window on a recap (Settings: "Watch while playing", "Summary after playing").
watch = {"on": False, "since": 0.0, "seen": False, "backups": 0}
DRY_GAME_SECONDS = 15
STALE_CHECKS = 30 * 60  # seconds: older checks are run again before a launch
for _a in sys.argv:  # --stale=N (tests): treat checks older than N seconds as stale
    if _a.startswith("--stale="):
        STALE_CHECKS = int(_a.split("=", 1)[1])  # --dry-launch: pretend the game runs this long


def game_running():
    if "--dry-launch" in sys.argv:
        return watch["on"] and time.time() - watch["since"] < DRY_GAME_SECONDS
    return paths.is_running("SkyrimSE.exe")


def start_watch():
    if not load_settings()["watch"] or watch["on"]:
        return
    watch.update(on=True, since=time.time(), seen=False, backups=0)
    set_state(watching=True)
    threading.Thread(target=watch_loop, daemon=True).start()


def watch_loop():
    try:
        while True:
            time.sleep(5)
            if game_running():  # (keeper() backs the saves up meanwhile)
                watch["seen"] = True
                set_state(game_running=True)
            elif watch["seen"] or time.time() - watch["since"] > 300:
                break
        log("game closed" if watch["seen"] else "game never started")
        if not watch["seen"]:
            return
        copied, _ = save_backup.backup(PROFILE)
        watch["backups"] += len(copied)
        recap = {
            "id": int(time.time()),
            "since": datetime.datetime.fromtimestamp(watch["since"]).isoformat(timespec="minutes"),
            "ended": datetime.datetime.now().isoformat(timespec="minutes"),
            "backups": watch["backups"],
            "crash": None,
        }
        crash = crash_report.newest(since=None if "--fake-crash" in sys.argv else watch["since"])  # test switch
        if crash:
            try:
                recap["crash"] = crash_report.analyze(crash)
                log("crash during the session: " + recap["crash"]["summary"])
            except Exception:
                recap["crash"] = {
                    "file": os.path.basename(crash),
                    "summary": "Crash log found, but it could not be read.",
                    "suspects": [],
                }
        set_state(game_running=False, recap=None)
        start_loading()
        with lock:
            t = state.get("_thread")
        if t:
            t.join()
        with lock:
            ch = state.get("chronicle") or []
        newest = ch[0] if ch else None
        if newest and newest.get("ended_utc"):
            ended = datetime.datetime.fromisoformat(newest["ended_utc"]).replace(tzinfo=datetime.UTC).timestamp()
            recap["session"] = newest if ended >= watch["since"] - 60 else None
            if "--fake-crash" in sys.argv:  # test switch: show the newest session as if just played
                recap["session"] = newest
        set_state(recap=recap)
    finally:
        watch["on"] = False
        set_state(watching=False)
        window_gone = time.time() - last_ping[0] > 8
        if window_gone:
            if watch["seen"] and load_settings()["recap"] and "--no-window" not in sys.argv:
                last_ping[0] = time.time() + 20
                edge_proc[0] = open_window("http://127.0.0.1:%d/#recap" % PORT)
            elif "--no-window" not in sys.argv:
                log("nothing to show - exiting")
                os._exit(0)


def keeper():
    """Every minute while Skyrim runs: copy new saves to the vault."""
    last = 0.0
    while True:
        time.sleep(15)
        if time.time() - last < 60:
            continue
        try:
            if game_running():
                last = time.time()
                copied, _ = save_backup.backup(PROFILE)
                if copied:
                    log("backed up %d save(s) while playing" % len(copied))
                    if watch["on"]:
                        watch["backups"] += len(copied)
                    set_state(backups=build_backups())
        except Exception:
            log("backup while playing failed: " + traceback.format_exc())


def hide_window():
    """Close the window but keep the server (watching the game)."""

    def later():
        time.sleep(1.0)
        if edge_proc[0] is not None:
            try:
                edge_proc[0].terminate()
            except OSError:
                pass
            edge_proc[0] = None

    threading.Thread(target=later, daemon=True).start()


def open_thing(what):
    if what == "priority" and os.path.exists(PRIORITY_FILE):
        os.startfile(PRIORITY_FILE)
        return {"ok": True}
    if what == "mo2":
        if paths.is_running("ModOrganizer.exe"):
            return {"ok": False, "error": "Mod Organizer is already open."}
        if "--dry-launch" not in sys.argv:
            subprocess.Popen(
                [os.path.join(paths.MO2, "ModOrganizer.exe"), "-p", PROFILE],
                cwd=paths.MO2,
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
            )
        return {"ok": True}
    if what == "analyzer":
        os.startfile(crash_report.ANALYZER)
        return {"ok": True}
    if what == "crashlog":
        with lock:
            rc = state.get("recap") or {}
        path = (rc.get("crash") or {}).get("path") or crash_report.newest()
        if path and os.path.exists(path):
            try:  # put the log on the clipboard too, ready to paste into the analyzer
                subprocess.run(
                    ["clip"], input=open(path, "rb").read(), creationflags=subprocess.CREATE_NO_WINDOW, timeout=10
                )
            except Exception:
                pass
            os.startfile(path)
            return {"ok": True}
        return {"ok": False, "error": "not found"}
    target = {
        "backups": save_backup.dest_dir(PROFILE),
        "saves": paths.saves_dir(PROFILE),
        "diary": os.path.join(sr.OUT_DIR, save_plan.DIARY),
    }.get(what)
    if target and os.path.exists(target):
        os.startfile(target)
        return {"ok": True}
    return {"ok": False, "error": "not found"}


def quit_soon():
    def bye():
        try:  # last copy of anything new, so "already backed up" holds
            save_backup.backup(PROFILE)
        except Exception:
            pass
        time.sleep(0.2)
        if edge_proc[0] is not None:
            try:
                edge_proc[0].terminate()
            except OSError:
                pass
        os._exit(0)

    threading.Thread(target=bye, daemon=True).start()


# ------------------------------------------------------------------------------------------- http
class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=HERE, **kw)

    def log_message(self, *a):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def local_ok(self):
        """Requests must come to 127.0.0.1/localhost on our port, and from our own page when a browser says
        where it comes from: another website open in a browser could otherwise launch, quit or change settings."""
        own = {"127.0.0.1:%d" % PORT, "localhost:%d" % PORT}
        if self.headers.get("Host", "") not in own:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {"http://" + h for h in own}

    def do_GET(self):
        if not self.local_ok():
            return self.send_json({"error": "forbidden"}, 403)
        last_ping[0] = time.time()
        if self.path.startswith("/api/settings"):
            return self.send_json(
                {"settings": load_settings(), "defaults": DEFAULTS, "choices": CHOICES, "ranges": RANGES}
            )
        if self.path.startswith("/api/state"):
            with lock:
                snap = {k: v for k, v in state.items() if not k.startswith("_")}
                snap["preflight"] = dict(state["preflight"], results=[list(r) for r in state["preflight"]["results"]])
            snap["game_running"] = state["game_running"]
            pw = sys.modules.get("prewarm")
            snap["prewarm"] = dict(pw.PROGRESS) if pw else None
            try:
                snap["priorities"] = priorities()
            except Exception:
                snap["priorities"] = None
            return self.send_json(snap)
        if self.path.startswith("/api/shot"):
            from urllib.parse import parse_qs, urlparse

            q = parse_qs(urlparse(self.path).query)
            try:
                data = shot_image(q.get("n", [""])[0], q.get("w", ["360"])[0])
            except Exception:
                log("shot: " + traceback.format_exc())
                data = None
            if not data:
                return self.send_json({"error": "no such screenshot"}, 404)
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "max-age=86400")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path.startswith("/api/thumb.png"):
            data = cache["thumb"]
            if not data:
                return self.send_json({"error": "no thumbnail"}, 404)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path in ("/", ""):
            self.path = "/index.html"
        if self.path.split("?")[0].endswith(".py"):
            return self.send_json({"error": "not here"}, 404)
        return super().do_GET()

    def do_POST(self):
        if not self.local_ok():
            return self.send_json({"error": "forbidden"}, 403)
        last_ping[0] = time.time()
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            body = {}
        p = self.path
        if p == "/api/ping":
            if time.time() - last_game_check[0] > 10 and not watch["on"]:  # tasklist is slow; every 10 s is plenty
                last_game_check[0] = time.time()
                set_state(game_running=game_running())
            return self.send_json({"ok": True})
        if p == "/api/launch":
            return self.send_json(launch(bool(body.get("force"))))
        if p == "/api/reload":
            return self.send_json({"ok": start_loading()})
        if p == "/api/backup":
            copied, pruned = save_backup.backup(PROFILE)
            set_state(backups=build_backups())
            return self.send_json({"ok": True, "copied": len(copied), "pruned": len(pruned)})
        if p == "/api/restore":
            return self.send_json(restore_save(body.get("file")))
        if p == "/api/open":
            return self.send_json(open_thing(body.get("what")))
        if p == "/api/settings":
            reset = bool(body.pop("reset", False))
            return self.send_json({"ok": True, "settings": save_settings(body, reset)})
        if p == "/api/hide":
            if not watch["on"]:
                quit_soon()
            else:
                hide_window()
            return self.send_json({"ok": True, "watching": watch["on"]})
        if p == "/api/recap-seen":
            set_state(recap=None)
            return self.send_json({"ok": True})
        if p == "/api/quit":
            quit_soon()
            return self.send_json({"ok": True})
        return self.send_json({"error": "unknown"}, 404)


def open_window(url):
    profile = os.path.join(os.environ.get("LOCALAPPDATA", HERE), "SkyrimLauncher", "edge")
    os.makedirs(profile, exist_ok=True)
    return subprocess.Popen(
        [
            EDGE,
            "--app=" + url,
            "--user-data-dir=" + profile,
            "--window-size=1440,880",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=Translate,msEdgeSidebar",
            "--hide-crash-restore-bubble",
            # keep the heartbeat ticking while the window sits behind the game
            "--disable-background-timer-throttling",
            "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding",
            "--autoplay-policy=no-user-gesture-required",
        ]
    )  # the menu music may start on its own


def watchdog():
    while True:
        time.sleep(2)
        quiet = time.time() - last_ping[0]
        # our own window still open: allow a long silence (a hidden window's timers can still be slowed
        # to once a minute); otherwise 8 s without a heartbeat means the window is gone
        alive = edge_proc[0] is not None and edge_proc[0].poll() is None
        if quiet > (600 if alive else 8) and not watch["on"]:
            log("window closed - exiting")
            os._exit(0)


class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        """A window closing mid-download is normal; anything else is logged in full."""
        if isinstance(sys.exc_info()[1], ConnectionError):
            return
        super().handle_error(request, client_address)


def main():
    url = "http://127.0.0.1:%d/" % PORT
    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError:  # already running: just open another window on it (never when asked for no window)
        if "--no-window" not in sys.argv:
            open_window(url)
        return
    log("launcher started")
    if not os.path.exists(os.path.join(HERE, "assets", "game", "sfx", "theme.ogg")):
        try:  # fonts and sounds come from the player's own game files; rebuild them if missing
            import build_assets

            build_assets.main()
        except Exception:
            log("asset build failed: " + traceback.format_exc())
    elif not os.path.exists(os.path.join(HERE, "assets", "game", "map", "markers", "4.svg")):
        try:  # the atlas came later: build just the map and its markers
            import build_assets

            build_assets.world_map()
            build_assets.map_markers()
        except Exception:
            log("map build failed: " + traceback.format_exc())
    start_loading()
    if ("--dry-launch" not in sys.argv or "--prewarm" in sys.argv) and not paths.is_running("SkyrimSE.exe"):
        import prewarm  # read the game's archives into Windows' file cache: first launch after a restart ~20 s faster

        threading.Thread(target=lambda: prewarm.warm(log=log), daemon=True).start()
    threading.Thread(target=keeper, daemon=True).start()
    if "--no-window" not in sys.argv:
        edge_proc[0] = open_window(url)
        last_ping[0] = time.time() + 20  # give the window time to come up
        threading.Thread(target=watchdog, daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
