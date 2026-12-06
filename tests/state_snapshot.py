r"""Keep what the launcher shows for your newest save (/api/state), and check later that it still shows the same.

    python tests/state_snapshot.py           store the state for the newest save
    python tests/state_snapshot.py --check   compare with the stored state for that save

Use it around a change that should not alter what the launcher shows (a refactor, or a part rewritten in another
language): store before, check after. It runs a test launcher on port 47399 with --no-window --dry-launch, which
only reads the saves. The copies live in .snapshots/state (ignored by git: they hold your own save's details).

Only the parts read from the save must match. The checks, backups and mod list also depend on what's around the
save (crash logs, the vault, Nexus), so differences there are listed but don't fail the check.
"""

import json
import os
import sys
import tempfile
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import selftest  # noqa: E402

ROOT = selftest.ROOT
STORE = os.path.join(ROOT, ".snapshots", "state")
FROM_SAVE = ("character", "progress", "chronicle", "journal", "atlas", "priorities")
AROUND = ("preflight", "backups", "modlist")
SHOWN = 30  # differences listed per part


def fetch():
    """(newest save's file name, the state for it), from a test launcher."""
    if selftest.port_in_use():
        raise SystemExit("state_snapshot: something is already on port %d; stop it first" % selftest.PORT)
    work = tempfile.mkdtemp(prefix="skyward-snapshot-")
    with open(os.path.join(work, "server.log"), "w") as log:
        server = selftest.start_server(log)
        try:
            if not (selftest.wait_for_server() and selftest.wait_for_load()):
                raise SystemExit("state_snapshot: the test launcher did not finish loading; see " + log.name)
            with urllib.request.urlopen(selftest.BASE + "api/state", timeout=30) as r:
                state = json.load(r)
        finally:
            selftest.stop_server(server)
    if state.get("errors") or not state.get("character"):
        steps = ", ".join(e.get("step", "?") for e in state.get("errors") or []) or "no save read"
        raise SystemExit("state_snapshot: loading failed (%s)" % steps)
    return state["character"]["save"], {k: state.get(k) for k in FROM_SAVE + AROUND}


def differences(a, b, path=""):
    if type(a) is not type(b):
        return ["%s: %s became %s" % (path or "/", short(a), short(b))]
    if isinstance(a, dict):
        out = []
        for k in sorted(set(a) | set(b), key=str):
            p = "%s/%s" % (path, k)
            if k not in b:
                out.append("%s: gone" % p)
            elif k not in a:
                out.append("%s: new, %s" % (p, short(b[k])))
            else:
                out += differences(a[k], b[k], p)
        return out
    if isinstance(a, list):
        if len(a) != len(b):
            return ["%s: %d items became %d" % (path, len(a), len(b))]
        return [d for i, (x, y) in enumerate(zip(a, b, strict=True)) for d in differences(x, y, "%s/%d" % (path, i))]
    return [] if a == b else ["%s: %s became %s" % (path, short(a), short(b))]


def short(v):
    text = json.dumps(v, ensure_ascii=False)
    return text if len(text) <= 60 else text[:57] + "..."


def stored_path(save):
    return os.path.join(STORE, "".join(c if c.isalnum() or c in " -_." else "_" for c in save) + ".json")


def main(argv):
    save, state = fetch()
    path = stored_path(save)
    if "--check" not in argv:
        os.makedirs(STORE, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"save": save, "state": state}, f, indent=1, ensure_ascii=False)
        print("stored the state for %s" % save)
        return 0
    if not os.path.exists(path):
        print("no stored state for %s (the newest save); store one first" % save)
        return 2
    with open(path, encoding="utf-8") as f:
        before = json.load(f)["state"]
    failed = False
    for part in FROM_SAVE + AROUND:
        found = differences(before.get(part), state.get(part), "/" + part)
        must = part in FROM_SAVE
        print(
            "%s  %s%s"
            % ("SAME" if not found else "DIFF" if must else "NOTE", part, "" if must else " (not only the save)")
        )
        for d in found[:SHOWN]:
            print("        " + d)
        if len(found) > SHOWN:
            print("        ... and %d more" % (len(found) - SHOWN))
        failed |= must and bool(found)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
