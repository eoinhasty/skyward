"""Finding Mod Organizer, the game and the saves on a PC Skyward hasn't seen (detect.py), and the setup page's
checks (launcher/setup.py). Every folder here is made up in a temporary folder; the registry is faked."""

import os

import pytest

from skyward import detect, paths


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """An empty made-up PC: no registry entries, no global MO2 instances, Documents in the temporary folder."""
    reg = {}
    monkeypatch.setattr(detect, "reg", lambda root, key, value="": reg.get((root, key, value)))
    monkeypatch.setattr(detect, "reg_subkeys", lambda root, key: [])
    monkeypatch.setattr(detect, "documents", lambda: str(tmp_path / "Documents"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData"))
    for var in ("ProgramFiles", "ProgramFiles(x86)"):
        monkeypatch.delenv(var, raising=False)
    return tmp_path, reg


def make_game(folder, gog=False):
    os.makedirs(folder, exist_ok=True)
    open(os.path.join(folder, "SkyrimSE.exe"), "wb").close()
    if gog:
        open(os.path.join(folder, "goggame-1.info"), "w").close()
    return str(folder)


def make_mo2(folder, game=None, profiles=("Default",), selected=None, local_saves=True, exe=True, name=None):
    os.makedirs(folder, exist_ok=True)
    if exe:
        open(os.path.join(folder, "ModOrganizer.exe"), "wb").close()
    lines = ["[General]", "gameName=%s" % (name or "Skyrim Special Edition")]
    if selected:
        lines.append("selected_profile=@ByteArray(%s)" % selected)
    if game:
        lines.append("gamePath=@ByteArray(%s)" % game.replace("\\", "\\\\"))
    with open(os.path.join(folder, "ModOrganizer.ini"), "w") as f:
        f.write("\n".join(lines) + "\n")
    for p in profiles:
        d = os.path.join(folder, "profiles", p)
        os.makedirs(d)
        open(os.path.join(d, "modlist.txt"), "w").close()
        with open(os.path.join(d, "settings.ini"), "w") as f:
            f.write("[General]\nLocalSaves=%s\n" % ("true" if local_saves else "false"))
    return str(folder)


# ------------------------------------------------------------------ Mod Organizer
def test_ini_values_lose_mo2s_byte_array_wrapping(tmp_path):
    (tmp_path / "a.ini").write_text("[General]\ngamePath=@ByteArray(C:\\\\Games\\\\Skyrim)\nKey=1\n")

    assert detect.read_ini(str(tmp_path / "a.ini"))["general"] == {"gamepath": "C:\\Games\\Skyrim", "key": "1"}


def test_a_portable_instance_is_found_below_a_root(pc):
    tmp, _ = pc
    game = make_game(tmp / "Steam" / "Skyrim Special Edition")
    mo2 = make_mo2(tmp / "Games" / "MO2", game=game, selected="Default")

    found = detect.mo2_instances([str(tmp)])

    assert found == [
        {"path": mo2, "exe": os.path.join(mo2, "ModOrganizer.exe"), "instance": "", "game": game, "profile": "Default"}
    ]


def test_an_instance_for_another_game_is_left_out(pc):
    tmp, _ = pc
    make_mo2(tmp / "MO2", name="Fallout 4")

    assert detect.mo2_instances([str(tmp)]) == []


def test_a_global_instance_uses_the_installed_mod_organizer(pc):
    tmp, reg = pc
    install = tmp / "Programs" / "Mod Organizer"
    install.mkdir(parents=True)
    (install / "ModOrganizer.exe").write_bytes(b"")
    reg[("HKCU", r"Software\Classes\nxm\shell\open\command", "")] = '"%s" "%%1"' % (install / "nxmhandler.exe")
    inst = make_mo2(tmp / "AppData" / "ModOrganizer" / "Skyrim SE", exe=False)

    found = detect.mo2_instances([])

    assert found[0]["path"] == inst
    assert found[0]["exe"] == str(install / "ModOrganizer.exe")
    assert found[0]["instance"] == "Skyrim SE"


# ------------------------------------------------------------------ the game
def test_steam_libraries_come_from_libraryfolders(pc):
    tmp, reg = pc
    steam = tmp / "Steam"
    (steam / "steamapps").mkdir(parents=True)
    other = tmp / "Library"
    (steam / "steamapps" / "libraryfolders.vdf").write_text(
        '"libraryfolders"\n{\n "0"\n {\n  "path" "%s"\n }\n "1"\n {\n  "path" "%s"\n }\n}\n'
        % (str(steam).replace("\\", "\\\\"), str(other).replace("\\", "\\\\"))
    )
    reg[("HKCU", r"Software\Valve\Steam", "SteamPath")] = str(steam)
    game = make_game(other / "steamapps" / "common" / "Skyrim Special Edition")

    assert detect.steam_libraries() == [str(steam), str(other)]
    assert detect.games() == [game]


def test_gog_copies_keep_their_saves_in_their_own_documents_folder(pc):
    tmp, _ = pc
    steam, gog = make_game(tmp / "steam"), make_game(tmp / "gog", gog=True)

    assert detect.docs_folder(steam).endswith(os.path.join("My Games", "Skyrim Special Edition"))
    assert detect.docs_folder(gog).endswith(os.path.join("My Games", "Skyrim Special Edition GOG"))


# ------------------------------------------------------------------ together
def test_suggest_picks_the_games_mo2_uses_and_its_default_profile(pc):
    tmp, _ = pc
    game = make_game(tmp / "Skyrim")
    mo2 = make_mo2(tmp / "MO2", game=game, profiles=("Alpha", "Default"), selected="Alpha")

    s = detect.suggest(roots=[str(tmp)])

    assert (s["mo2"], s["game"], s["profiles"]) == (mo2, game, ["Alpha", "Default"])
    assert s["profile"] == "Alpha"  # the one MO2 has selected
    assert s["saves"] == os.path.join(mo2, "profiles", "Alpha", "saves")


def test_suggest_keeps_the_profile_already_chosen(pc):
    tmp, _ = pc
    make_mo2(tmp / "MO2", profiles=("Alpha", "Beta"), selected="Alpha")

    assert detect.suggest({"profile": "Beta"}, roots=[str(tmp)])["profile"] == "Beta"


def test_without_local_saves_the_saves_are_under_documents(pc):
    tmp, _ = pc
    game = make_game(tmp / "Skyrim")
    mo2 = make_mo2(tmp / "MO2", game=game, local_saves=False)

    s = detect.suggest(roots=[str(tmp)])

    assert s["saves"] == os.path.join(str(tmp), "Documents", "My Games", "Skyrim Special Edition", "Saves")
    assert s["mo2"] == mo2


def test_suggest_on_an_empty_pc_finds_nothing(pc):
    tmp, _ = pc

    s = detect.suggest(roots=[str(tmp)])

    assert (s["mo2"], s["game"], s["profile"], s["found"]) == (None, None, None, {"mo2": [], "game": []})


# ------------------------------------------------------------------ the setup page's checks
def test_setup_check_names_each_problem(pc):
    from skyward.launcher import setup

    tmp, _ = pc
    c = setup.check({"mo2": str(tmp), "game": str(tmp), "backups": "relative"})

    assert set(c["errors"]) == {"mo2", "game", "backups"}
    assert c["ok"] is False


def test_setup_check_accepts_good_folders(pc):
    from skyward.launcher import setup

    tmp, _ = pc
    game = make_game(tmp / "Skyrim")
    mo2 = make_mo2(tmp / "MO2", profiles=("Alpha", "Default"))

    c = setup.check({"mo2": mo2, "game": game, "backups": str(tmp / "vault")})

    assert c["ok"] is True, c["errors"]
    assert c["profile"] == "Default"
    assert c["mo2_exe"] == os.path.join(mo2, "ModOrganizer.exe")


def test_setup_refuses_backups_inside_the_save_folder(pc):
    from skyward.launcher import setup

    tmp, _ = pc
    mo2 = make_mo2(tmp / "MO2")
    saves = os.path.join(mo2, "profiles", "Default", "saves")

    c = setup.check({"mo2": mo2, "game": make_game(tmp / "Skyrim"), "backups": os.path.join(saves, "copies")})

    assert "backups" in c["errors"]


def test_setup_in_a_test_run_writes_nothing(pc, monkeypatch):
    from skyward.launcher import setup

    tmp, _ = pc
    monkeypatch.setattr(paths, "save_config", lambda v: pytest.fail("wrote paths.json"))
    monkeypatch.setattr(setup, "restart_soon", lambda: pytest.fail("restarted"))
    body = {"mo2": make_mo2(tmp / "MO2"), "game": make_game(tmp / "Skyrim"), "backups": str(tmp / "vault")}

    assert setup.apply(body)["dry"] is True


def test_setup_without_backups_needs_no_backup_folder(pc):
    from skyward.launcher import setup

    tmp, _ = pc
    c = setup.check({"mo2": make_mo2(tmp / "MO2"), "game": make_game(tmp / "Skyrim"), "backup": False, "backups": ""})

    assert c["ok"] is True, c["errors"]
    assert c["backup"] is False


def test_setup_without_mod_organizer_needs_only_the_game(pc):
    from skyward.launcher import setup

    tmp, _ = pc
    c = setup.check({"use_mo2": False, "mo2": "", "game": make_game(tmp / "Skyrim"), "backups": str(tmp / "vault")})

    assert c["ok"] is True, c["errors"]
    assert c["profile"] is None and c["profiles"] == []
    assert c["saves"] == os.path.join(str(tmp), "Documents", "My Games", "Skyrim Special Edition", "Saves")


def test_setup_without_mod_organizer_saves_that_choice(pc, monkeypatch):
    import sys

    from skyward.launcher import setup

    tmp, _ = pc
    saved = {}
    monkeypatch.setattr(sys, "argv", [a for a in sys.argv if a != "--dry-launch"])
    monkeypatch.setattr(paths, "save_config", saved.update)
    monkeypatch.setattr(setup, "SETTINGS_FILE", str(tmp / "settings.json"))
    monkeypatch.setattr(setup, "restart_soon", lambda: None)
    monkeypatch.setattr(setup, "log", lambda text: None)
    body = {"use_mo2": False, "mo2": make_mo2(tmp / "MO2"), "game": make_game(tmp / "Skyrim"), "backup": False}

    assert setup.apply(body)["ok"] is True
    assert saved["mo2"] == "" and saved["game"] == str(tmp / "Skyrim")  # "": don't look for one next time


def test_suggest_remembers_a_setup_without_mod_organizer(pc):
    tmp, _ = pc
    make_mo2(tmp / "MO2", game=make_game(tmp / "Skyrim"))

    assert detect.suggest({"mo2": ""}, roots=[str(tmp)])["use_mo2"] is False
    assert detect.suggest({}, roots=[str(tmp)])["use_mo2"] is True


def test_the_games_own_plugin_list_is_under_local_appdata(pc):
    tmp, _ = pc
    assert detect.local_folder(make_game(tmp / "Steam")) == os.path.join(str(tmp), "AppData", "Skyrim Special Edition")
    assert detect.local_folder(make_game(tmp / "GOG", gog=True)).endswith("Skyrim Special Edition GOG")


def test_the_folder_dialog_never_opens_without_a_window(monkeypatch):
    from skyward.launcher import setup

    monkeypatch.setattr("sys.argv", ["x", "--no-window", "--dry-launch"])

    assert setup.pick_folder("C:\\")["ok"] is False


# ------------------------------------------------------------------ launching through MO2
def test_launch_uses_the_entry_that_runs_skse_whatever_its_name():
    ini = {
        "customexecutables": {
            "1\\title": "Play",
            "1\\binary": "C:/Games/Skyrim/SkyrimSE.exe",
            "2\\title": "Skyrim (script extender)",
            "2\\binary": "C:/Games/Skyrim/skse64_loader.exe",
        }
    }

    assert detect.launch_shortcut(ini) == "Skyrim (script extender)"


def test_launch_falls_back_to_the_game_then_to_skse():
    game_only = {"customexecutables": {"1\\title": "Play", "1\\binary": "C:/Games/Skyrim/SkyrimSE.exe"}}

    assert detect.launch_shortcut(game_only) == "Play"
    assert detect.launch_shortcut({}) == "SKSE"


# ------------------------------------------------------------------ backups off
def test_backups_turned_off_copy_nothing_unless_asked(save_dirs, monkeypatch):
    from conftest import write_save

    from skyward.saves import save_backup

    saves, vault = save_dirs
    write_save(saves, "Save1.ess")
    monkeypatch.setattr(save_backup, "ENABLED", False)

    assert save_backup.backup() == ([], [])
    assert save_backup.backup(force=True)[0]
    assert (vault / paths.PROFILE / "Save1.ess").exists()
