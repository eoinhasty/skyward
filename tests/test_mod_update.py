"""Updating a mod in place (launch/mod_update.py), the update list (preflight.update_summary) and the launcher's
job (launcher/mod_updates.py). Everything runs on made-up mods and zips in a temporary folder; nothing asks Nexus."""

import os
import zipfile

import pytest

from skyward import paths
from skyward.launch import mod_update, preflight, update_check
from skyward.launcher import appstate, mod_updates

META = """[General]
gameName=SkyrimSE
modid=123
version=1.0.0
newestVersion=1.0.0
installationFile=Cool Mod 1.0.zip

[installedFiles]
1\\modid=123
1\\fileid=10
size=1
"""

FILES = [
    {"fileId": 10, "name": "Cool Mod", "version": "1.0.0", "category": "OLD_VERSION", "date": 100},
    {"fileId": 11, "name": "Cool Mod", "version": "1.1.0", "category": "MAIN", "date": 200},
    {"fileId": 12, "name": "Cool Mod - Patch", "version": "1.1.0", "category": "OPTIONAL", "date": 300},
    {"fileId": 13, "name": "Cool Mod", "version": "2.0.0-beta", "category": "ARCHIVED", "date": 400},
]


def zipped(path, files):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)


@pytest.fixture
def mo2(tmp_path, monkeypatch):
    """A made-up Mod Organizer folder: one installed mod from an old zip (option folder "Main/"), the new zip
    downloaded beside it, with its .meta."""
    mods, dl = tmp_path / "mods", tmp_path / "downloads"
    mod = mods / "Cool Mod"
    (mod / "SKSE").mkdir(parents=True)
    dl.mkdir()
    monkeypatch.setattr(paths, "MODS", str(mods))
    monkeypatch.setattr(paths, "MO2", str(tmp_path))
    monkeypatch.setattr(mod_update, "downloads_dir", lambda: str(dl))
    (mod / "meta.ini").write_text(META, encoding="utf-8")
    old = {
        "Main/Cool.esp": "esp 1",
        "Main/SKSE/cool.ini": "setting=1",
        "Main/Dropped.bsa": "gone soon",
        "Other/Cool.esp": "the other option",
        "readme.txt": "old",
    }
    zipped(dl / "Cool Mod 1.0.zip", old)
    (mod / "Cool.esp").write_text("esp 1")
    (mod / "SKSE" / "cool.ini").write_text("setting=2")  # the user changed it
    (mod / "Dropped.bsa").write_text("gone soon")
    (mod / "mine.txt").write_text("the user's own")
    new = {
        "Main/Cool.esp": "esp 2",
        "Main/SKSE/cool.ini": "setting=1\nnew=1",
        "Main/Added.bsa": "new in 1.1",
        "Other/Cool.esp": "the other option 2",
        "readme.txt": "new",
    }
    zipped(dl / "Cool Mod 1.1.zip", new)
    (dl / "Cool Mod 1.1.zip.meta").write_text("[General]\nmodID=123\nfileID=11\ninstalled=false\n")
    return mod, dl


def test_target_is_the_newest_file_with_the_installed_name_not_moved_to_old():
    assert update_check.target(FILES, 10)["fileId"] == 11
    assert update_check.target(FILES, 11) is None  # 13 has the name but is archived
    assert update_check.target(FILES, 99) is None  # the installed file isn't on Nexus any more


def test_flags():
    assert mod_update.flags("1.9", "2.0") == ["major"]
    assert mod_update.flags("1.0.0", "1.1.0") == []
    assert mod_update.flags("1.0", "1.1-beta") == ["beta"]


def test_job_reads_meta_and_finds_the_download(mo2):
    mod, dl = mo2
    job = mod_update.Job("Cool Mod", files=FILES)
    assert (job.domain, job.modid, job.old_fid, job.fid, job.version) == ("skyrimspecialedition", 123, 10, 11, "1.1.0")
    assert "skyrimspecialedition/mods/123?tab=files&file_id=11" in job.url()
    assert mod_update.downloaded(job, str(dl)) == str(dl / "Cool Mod 1.1.zip")


def test_unfinished_download_is_not_used(mo2):
    mod, dl = mo2
    (dl / "Cool Mod 1.1.zip.unfinished").write_text("")
    assert mod_update.downloaded(mod_update.Job("Cool Mod", files=FILES), str(dl)) is None


def test_job_without_a_newer_file_says_why(mo2):
    with pytest.raises(mod_update.UpdateError):
        mod_update.Job("Cool Mod", files=[f for f in FILES if f["fileId"] != 11])


def test_plan_and_apply(mo2):
    mod, dl = mo2
    job = mod_update.Job("Cool Mod", files=FILES)
    job.archive = mod_update.downloaded(job, str(dl))
    p = mod_update.plan(job, str(dl))
    try:
        assert sorted(r for _, r in p.copy) == ["Added.bsa", "Cool.esp"]
        assert p.kept == ["SKSE/cool.ini"]
        assert p.removed == ["Dropped.bsa"]
        assert p.unknown == ["mine.txt"]
        assert not p.problems
        bdir = mod_update.apply(job, p)
    finally:
        p.cleanup()
    assert (mod / "Cool.esp").read_text() == "esp 2"  # from Main/, the option it was installed from
    assert (mod / "Added.bsa").read_text() == "new in 1.1"
    assert (mod / "SKSE" / "cool.ini").read_text() == "setting=2"
    assert not (mod / "Dropped.bsa").exists()
    assert (mod / "mine.txt").exists()
    assert os.path.isfile(os.path.join(bdir, "Dropped.bsa"))  # the old copy
    meta = (mod / "meta.ini").read_text(encoding="utf-8")
    assert "version=1.1.0" in meta and "1\\fileid=11" in meta and "installationFile=Cool Mod 1.1.zip" in meta
    assert "installed=true" in (dl / "Cool Mod 1.1.zip.meta").read_text()
    assert all(not os.path.exists(t) for t in p.temps)


def test_without_the_old_archive_changed_settings_are_kept(mo2):
    mod, dl = mo2
    os.remove(dl / "Cool Mod 1.0.zip")
    job = mod_update.Job("Cool Mod", files=FILES)
    job.archive = mod_update.downloaded(job, str(dl))
    p = mod_update.plan(job, str(dl))
    p.cleanup()
    assert p.kept == ["SKSE/cool.ini"]
    assert p.problems == ["Cool.esp is in several option folders of the new file"]  # Main/ or Other/: unknown
    with pytest.raises(mod_update.UpdateError):
        mod_update.apply(job, p)


def test_zip_with_paths_out_of_the_folder_is_refused(tmp_path):
    bad = tmp_path / "bad.zip"
    zipped(bad, {"../escape.txt": "x"})
    with pytest.raises(mod_update.UpdateError):
        mod_update.extract(str(bad))


# ------------------------------------------------------------------ the update list
def entry(name, notes=(), update=None, version="1.0"):
    return {"name": name, "modid": 1, "version": version, "nexus": "2.0", "notes": list(notes), "update": update}


def test_update_summary_lists_real_updates_and_what_can_be_updated():
    mods = [
        entry("Same", ["newer: 'Same' v1.1 (2026-01-01, file 5)"], {"fileid": 5, "name": "Same", "version": "1.1"}),
        entry("Variant", ["newer: 'Variant 2K' v1.1 (2026-01-01, file 6)"]),  # another size: not an update
        entry("Archived", ["installed file now ARCHIVED"]),
        entry("Major", [], {"fileid": 7, "name": "Major main", "version": "2.0"}),
        entry("Fine"),
    ]
    row, updatable = preflight.update_summary(mods)
    assert row[0] == "INFO" and row[2].startswith("3 mods have a newer version")
    assert [d.split()[0] for d in row[3]] == ["Same", "Archived", "Major"]
    assert [(m["name"], m["fileid"], m["flags"]) for m in updatable] == [("Same", 5, []), ("Major", 7, ["major"])]


def test_update_summary_all_current():
    row, updatable = preflight.update_summary([entry("Fine")])
    assert row[0] == "OK" and updatable == []


# ------------------------------------------------------------------ the launcher's job
@pytest.fixture
def job_state(monkeypatch):
    monkeypatch.setitem(appstate.state, "mod_updates", [{"name": "Cool Mod", "fileid": 11, "flags": []}])
    monkeypatch.setitem(appstate.state, "mod_update_job", None)
    monkeypatch.setitem(appstate.state, "game_running", False)


def test_start_refuses_unknown_mods_and_a_running_game(job_state, monkeypatch):
    assert not mod_updates.start(["Nope"])["ok"]
    monkeypatch.setitem(appstate.state, "game_running", True)
    assert "Skyrim" in mod_updates.start(["Cool Mod"])["error"]


def test_a_test_run_changes_nothing(job_state, monkeypatch):
    monkeypatch.setattr(
        mod_updates.threading,
        "Thread",
        lambda target, args, daemon: type("T", (), {"start": lambda s: target(*args)})(),
    )
    assert mod_updates.start(["Cool Mod"])["ok"]
    job = appstate.state["mod_update_job"]
    assert not job["running"] and job["mods"][0]["status"] == "done" and "test run" in job["mods"][0]["note"]
