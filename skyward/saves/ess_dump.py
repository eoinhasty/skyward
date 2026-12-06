"""Everything the save reader takes from a save, as JSON: the header, plugin lists, form ids, global data,
change forms and the Papyrus block. The tests compare it with stored copies, and a second reader (such as a
port to another language) can be checked against it on the same save.

    python -m skyward.saves.ess_dump SAVE.ess [OUT.json]
"""

import hashlib
import json
import sys

from . import ess


def digest(data):
    """A short fingerprint of a block of bytes, for blocks too large to list."""
    return {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()[:16]}


def value(v):
    """A Papyrus variable as JSON: refs and arrays become [kind, handle]."""
    return list(v) if isinstance(v, tuple) else v


def dump(s):
    h = dict(s.header)
    papyrus = s.papyrus()
    return {
        "header": h,
        "shot": digest(s.shot),
        "form_version": s.form_version,
        "plugins": s.plugins,
        "light_plugins": s.light_plugins,
        "formids": s.formids,
        "global_data": {str(t): digest(d) for t, d in sorted(s.global_data().items())},
        "misc_stats": ess.misc_stats(s, with_cat=True),
        "globals": [[fid, v] for fid, v in ess.saved_globals(s)],
        "change_forms": [
            {"form": fid, "type": t, "flags": flags, "version": ver, "data": digest(data)}
            for fid, t, flags, ver, data in s.change_forms()
        ],
        "papyrus": {
            "size": papyrus["size"],
            "strings": len(papyrus["strings"]),
            "scripts": {k: list(v) for k, v in sorted(papyrus["scripts"].items())},
            "instances": [list(i) for i in papyrus["instances"]],
            "vars": {str(iid): {k: value(v) for k, v in members.items()} for iid, members in papyrus["vars"].items()},
        },
    }


def to_json(data):
    return json.dumps(data, indent=1, ensure_ascii=False) + "\n"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    text = to_json(dump(ess.Save(argv[0])))
    if len(argv) > 1:
        with open(argv[1], "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
