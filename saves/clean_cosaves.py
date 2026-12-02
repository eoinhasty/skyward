r"""Delete orphaned SKSE co-saves: .skse files whose .ess save no longer exists (the game rotated or deleted it).

Run:  python -I clean_cosaves.py [--profile Default] [--go]
Without --go it only lists what would go. Files changed in the last 10 minutes are left alone, so a save
the game is writing right now is never touched. Only .skse files without a same-named .ess are removed."""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the tools folder
from paths import saves_dir  # noqa: E402

RECENT = 600  # seconds


def orphans(folder):
    names = os.listdir(folder)
    saves = {os.path.splitext(n)[0] for n in names if n.lower().endswith(".ess")}
    now = time.time()
    return [
        os.path.join(folder, n)
        for n in sorted(names)
        if n.lower().endswith(".skse")
        and os.path.splitext(n)[0] not in saves
        and now - os.path.getmtime(os.path.join(folder, n)) > RECENT
    ]


def main():
    args = sys.argv[1:]
    profile = args[args.index("--profile") + 1] if "--profile" in args else "Default"
    folder = saves_dir(profile)
    todo = orphans(folder)
    size = sum(os.path.getsize(p) for p in todo)
    print("%s: %d orphaned co-save(s), %.1f MB" % (folder, len(todo), size / 1048576))
    if "--go" not in args:
        for p in todo[:10]:
            print("  " + os.path.basename(p))
        if len(todo) > 10:
            print("  ... and %d more" % (len(todo) - 10))
        print("Dry run - add --go to delete them.")
        return
    gone = 0
    for p in todo:
        try:
            os.remove(p)
            gone += 1
        except OSError as e:
            print("  could not delete %s: %s" % (os.path.basename(p), e))
    print("Deleted %d file(s)." % gone)


if __name__ == "__main__":
    main()
