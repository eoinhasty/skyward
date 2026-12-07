import datetime
import os
import time

from conftest import write_save

from skyward.saves import save_backup


def test_backup_copies_new_saves_with_their_cosaves(save_dirs):
    saves, vault = save_dirs
    write_save(saves, "Save1.ess")

    copied, pruned = save_backup.backup("Default")

    assert copied == ["Save1.ess"]
    assert pruned == []
    assert sorted(os.listdir(vault / "Default")) == ["Save1.ess", "Save1.skse"]


def test_backup_skips_a_save_the_game_may_still_be_writing(save_dirs):
    saves, _ = save_dirs
    write_save(saves, "Quicksave.ess", age=0)

    copied, _ = save_backup.backup("Default")

    assert copied == []


def test_backup_does_not_copy_the_same_save_twice(save_dirs):
    saves, _ = save_dirs
    write_save(saves, "Save1.ess")
    save_backup.backup("Default")

    copied, _ = save_backup.backup("Default")

    assert copied == []


def test_prune_keeps_recent_days_whole_and_one_save_per_older_day(tmp_path, monkeypatch):
    monkeypatch.setattr(save_backup, "KEEP_DAYS", 14)
    day = 86400
    midnight = datetime.datetime.combine(datetime.date.today(), datetime.time()).timestamp()
    old_morning = write_save(tmp_path, "old_morning.ess", age=time.time() - (midnight - 30 * day + 9 * 3600))
    old_evening = write_save(tmp_path, "old_evening.ess", age=time.time() - (midnight - 30 * day + 21 * 3600))
    recent_a = write_save(tmp_path, "recent_a.ess", age=2 * day + 3600)
    recent_b = write_save(tmp_path, "recent_b.ess", age=2 * day)

    gone = save_backup.prune(str(tmp_path))

    assert gone == ["old_morning.ess"]
    assert not os.path.exists(old_morning)
    assert not os.path.exists(os.path.splitext(old_morning)[0] + ".skse")
    assert all(os.path.exists(p) for p in (old_evening, recent_a, recent_b))


def test_prune_leaves_files_newer_than_the_cutoff_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(save_backup, "KEEP_DAYS", 14)
    for i in range(5):
        write_save(tmp_path, "s%d.ess" % i, age=i * 60)

    assert save_backup.prune(str(tmp_path)) == []
    assert len([n for n in os.listdir(tmp_path) if n.endswith(".ess")]) == 5


def test_looking_at_an_empty_vault_makes_no_folder(save_dirs):
    _saves, vault = save_dirs
    assert save_backup.summary("Default") == (0, 0, None)
    assert not vault.exists()


def test_no_save_folder_yet_means_nothing_to_back_up(tmp_path, monkeypatch):
    from skyward.saves import save_backup

    monkeypatch.setattr(save_backup, "saves_dir", lambda *a: str(tmp_path / "Saves"))
    monkeypatch.setattr(save_backup, "dest_dir", lambda *a: str(tmp_path / "vault"))
    assert save_backup.backup(force=True) == ([], [])
    assert not (tmp_path / "vault").exists()
