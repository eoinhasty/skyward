"""Made-up saves, stored in tests/data/saves with what the reader must make of each (ess_dump's JSON).

The stored files are the fixed reference: a reader written in another language can be checked against the same
.ess and .json pairs. After a deliberate change to the reader or to the saves below, rewrite them with
`pytest tests/test_ess_snapshots.py --update-snapshots` and look over the diff.
"""

import json
import os

import esswriter as w
import pytest

from skyward.saves import ess, ess_dump

DATA = os.path.join(os.path.dirname(__file__), "data", "saves")

PAPYRUS = w.papyrus(
    scripts=[
        ("WatchQuest", "", ["Stage"]),
        ("LanternQuest", "WatchQuest", ["Count", "Keeper", "Ratio", "Lit", "Target", "Spares", "Wicks", "Owner"]),
    ],
    instances=[
        (0x10, "LanternQuest", 0x400D62, [10, 7, "Hollis", 0.75, True, ("ref", 0x20), ("array", 5), ("array", 6, "Int"), None]),
        (0x11, "WatchQuest", 0x000002, [3], 4),  # flag 4: one more field before the values
        (0x12, "NotDeclared", 0x800001, [1, -2]),  # no script entry: the values keep their positions
    ],
    arrays=[(5, 3), (6, 1)],
    refs=2,
    active=1,
)  # fmt: skip

FULL = dict(
    name="Ysolde Varn",
    level=23,
    location="Greywater",
    game_time="61.23.05",
    race="BretonRace",
    sex=1,
    xp=120.5,
    xp_needed=900.0,
    filetime=134096000000000000,
    number=412,
    shot=(4, 3),
    plugins=["Skyrim.esm", "Update.esm", "Lantern Lights.esp"],
    light=["Quieter Footsteps.esl"],
    formids=[0x00012E46, 0x02000D62, 0xFE001800],
    stats=[("Locations Discovered", 0, 147), ("Gold Found", 2, 21450), ("Days Passed", 0, 88)],
    globals_=[(0x400039, 3.0), (0x000001, 0.25), (0x800010, -1.0)],
    papyrus_block=PAPYRUS,
    change_forms=[
        dict(ref=0x400014, form_type=7, data=b"\x01\x02\x03", flags=0x80000000),
        dict(ref=0x000002, form_type=1, data=bytes(range(256)) * 2, flags=0x3, version=74, compress=True),
        dict(ref=0x800004, form_type=9, data=b"\xaa" * 70000, flags=0x1),  # sizes need 4 bytes
        dict(ref=0x000003, form_type=0, data=b"rest"),
    ],
    extra={7: b"rain", 112: b"\x00\x01"},
    worldspaces=[0x0000003C],
)

SAVES = {
    "full_lz4": dict(FULL, compression=2),
    "full_zlib": dict(FULL, compression=1),
    "plain": dict(FULL, compression=0, change_forms=FULL["change_forms"][:2]),
    "old_format": dict(  # an older save: header version 9 (no compression field, RGB screenshot), no light plugins
        version=9,
        compression=0,
        form_version=74,
        name="Corin",
        plugins=["Skyrim.esm"],
        shot=(3, 2),
        stats=[("Locations Discovered", 0, 2)],
    ),  # fmt: skip
    "empty": dict(name="Nobody", plugins=[]),
}


def stored(name, ext):
    return os.path.join(DATA, name + ext)


def read(path):
    return json.loads(ess_dump.to_json(ess_dump.dump(ess.Save(path))))


@pytest.mark.parametrize("name", sorted(SAVES))
def test_stored_save_reads_as_expected(name, request, tmp_path):
    if request.config.getoption("--update-snapshots"):
        os.makedirs(DATA, exist_ok=True)
        with open(stored(name, ".ess"), "wb") as f:
            f.write(w.save(**SAVES[name]))
        with open(stored(name, ".json"), "w", encoding="utf-8", newline="\n") as f:
            f.write(ess_dump.to_json(ess_dump.dump(ess.Save(stored(name, ".ess")))))
    with open(stored(name, ".json"), encoding="utf-8") as f:
        expected = json.load(f)

    assert read(stored(name, ".ess")) == expected
    fresh = tmp_path / "fresh.ess"
    fresh.write_bytes(w.save(**SAVES[name]))
    assert read(str(fresh)) == expected, "the save definition no longer matches its stored copy"


@pytest.mark.parametrize("name", sorted(SAVES))
def test_read_plugins_agrees_with_the_full_reader(name):
    s = ess.Save(stored(name, ".ess"))

    assert ess.read_plugins(stored(name, ".ess")) == (s.plugins, s.light_plugins)


def test_the_full_save_decodes_every_part():
    d = read(stored("full_lz4", ".ess"))

    assert d["header"]["name"] == "Ysolde Varn" and d["header"]["level"] == 23
    assert d["misc_stats"]["Gold Found"] == [2, 21450]
    assert d["globals"] == [[0x39, 3.0], [0x00012E46, 0.25], [0xFF000010, -1.0]]
    assert [c["form"] for c in d["change_forms"]] == [0x14, 0x02000D62, 0xFF000004, 0xFE001800]
    assert [c["data"]["size"] for c in d["change_forms"]] == [3, 512, 70000, 4]
    lantern = d["papyrus"]["vars"][str(0x10)]
    assert lantern["Stage"] == 10 and lantern["Keeper"] == "Hollis" and lantern["Lit"] is True
    assert lantern["Target"] == ["ref", 0x20] and lantern["Owner"] is None
    assert d["papyrus"]["vars"][str(0x11)] == {"Stage": 3}
    assert d["papyrus"]["vars"][str(0x12)] == {"#0": 1, "#1": -2}


def test_the_compressor_makes_real_lz4_matches():
    data = b"lantern " * 50 + b"end of it all"
    packed = w.lz4_compress(data)

    assert len(packed) < len(data) // 4
    assert ess.lz4_block(packed, len(data)) == data


@pytest.mark.local
def test_a_real_save_rebuilt_by_the_writer_reads_the_same(tmp_path):
    """The writer covers everything the reader reads: rebuild the newest real save from what was read, and
    the rebuilt file must read the same. Nothing of the real save is kept."""
    from skyward import paths

    if not os.path.isdir(paths.saves_dir()):
        pytest.skip("no save folder on this PC")
    s = ess.Save(ess.latest())
    h = s.header
    r = ess.R(s.body, s.flt["changeforms"] - s.base)
    forms = []
    for _ in range(s.flt["changeform_count"]):
        ref, flags, t, ver = r.refid(), r.u32(), r.u8(), r.u8()
        size = (r.u8, r.u16, r.u32)[t >> 6]
        l1, l2 = size(), size()
        data = r.take(l1)
        forms.append(
            dict(ref=ref, form_type=t & 0x3F, data=ess.zlib.decompress(data) if l2 else data, flags=flags,
                 version=ver, compress=bool(l2))
        )  # fmt: skip
    rebuilt = tmp_path / "rebuilt.ess"
    rebuilt.write_bytes(
        w.save(
            **{k: h[k] for k in ("name", "level", "location", "game_time", "race", "sex", "xp", "xp_needed")},
            filetime=h["filetime"],
            number=h["number"],
            version=h["version"],
            compression=1,
            shot=(h["shot_w"], h["shot_h"]),
            pixels=s.shot,
            form_version=s.form_version,
            plugins=s.plugins,
            light=s.light_plugins,
            formids=s.formids,
            raw_blocks=s.global_data(),
            change_forms=forms,
        )  # fmt: skip
    )
    original, copy = ess_dump.dump(s), ess_dump.dump(ess.Save(str(rebuilt)))
    original["header"]["compression"] = copy["header"]["compression"] = None

    assert copy == original
