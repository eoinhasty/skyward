# Skyward

A launcher and save companion for modded Skyrim Special Edition, with or without Mod Organizer 2 and SKSE.

Skyward opens before the game. It reads your newest save, checks your setup for problems that break
saves, backs your saves up while you play, and starts the game (through Mod Organizer, if you use it).

- **Home** shows your character, your last session and what's next, with a Continue button. With
  [Start On Save](https://www.nexusmods.com/skyrimspecialedition/mods/50054) installed, Continue goes straight
  into your newest save, and Main menu starts the game at its menu instead.
- **Preparations** checks for missing masters, plugins that changed since your save, SKSE plugins that
  failed to load, recent crashes, save bloat and mod updates on Nexus.
- **Progress** shows your skills on the real perk trees, plus collections and deeds.
- **Journal** lists your active quests and where they lead.
- **Atlas** maps every place you've found and cleared.
- **Chronicle** is a diary of each play session, with its screenshots.
- **Vault** keeps your save backups on another drive and restores any of them.
- **Settings** holds the sound, look and launch options. With Mod Organizer it also chooses the profile you
  play; each profile has its own saves, checks and folder in the vault. **About** has the version and the
  licence.
- When a newer Skyward is out on GitHub, a line under the menu says so and opens its page. It asks once a day
  and can be turned off in Settings.

| Home | Progress |
| --- | --- |
| ![Home](docs/screenshots/continue.jpg) | ![Progress](docs/screenshots/progress.jpg) |
| **Atlas** | **Vault** |
| ![Atlas](docs/screenshots/atlas.jpg) | ![Vault](docs/screenshots/vault.jpg) |

These come from the demo (`python -m skyward.launcher --demo`): an invented character and progress, shown
with the fonts, map and backdrops built from the game in step 2 of Setup.

## Requirements

- Windows 10 or 11.
- For the source zip only: Python 3.12, with Pillow, numpy and fontTools (`pip install -r requirements.txt`),
  and Microsoft Edge. The installer brings its own copy of all of these.
- [ffmpeg](https://ffmpeg.org) on the PATH, once, to build the launcher's sounds from the game's (the first
  start, or step 2 of Setup), for example `winget install Gyan.FFmpeg`.
- Skyrim Special Edition (Steam or GOG). Mod Organizer 2 (a portable or a global instance) and SKSE are
  optional: without Mod Organizer, Skyward reads the game's own plugin list and starts SKSE, or the game
  itself, from the game folder. Mod updates on Nexus are checked only with Mod Organizer.
- Nothing extra for the Atlas: the map is drawn from the game's own terrain LOD and the icons come from its own
  map art. Terrain LOD generated with xLODGen makes the map sharper (roads and paths show), and with
  [SkyUI](https://www.nexusmods.com/skyrimspecialedition/mods/12604) installed the icons are SkyUI's.

## Setup

### With the installer

Download `Skyward_X_x64-setup.exe` from the newest release on
[Releases](https://github.com/eoinhasty/skyward/releases) and run it. It installs for your user only (no admin
rights) and adds Skyward to the Start menu. The installer isn't signed, so Windows may show "Windows protected
your PC" the first time: choose **More info**, then **Run anyway**. A newer version installs over the old one,
and uninstalling (Windows Settings → Apps) keeps your folders, settings and backups.

On its first start Skyward finds your game and Mod Organizer, as in step 1 below, and builds its art and
sound from your own game files (step 2), which takes about half a minute. To build them again later, for
example after generating terrain LOD for the Atlas, run:

```
"%LOCALAPPDATA%\Skyward\skyward-server\skyward-server.exe" -m skyward.launcher.build_assets
```

### From the source zip

Download the source zip of the newest release from [Releases](https://github.com/eoinhasty/skyward/releases)
and unzip it anywhere (or `git clone https://github.com/eoinhasty/skyward`). A newer version can go over the
old folder: your folders, settings and backups live elsewhere. Then, in that folder, install the libraries it
uses, once:

```
pip install -r requirements.txt
```

1. Nothing to set by hand: the first time it starts, Skyward looks for Mod Organizer, the game (Steam or
   GOG), your profile and its save folder, and asks you to check them and choose a backup folder. Untick
   "I use Mod Organizer" if your mods go straight into the game's Data folder. It
   keeps them in `paths.json`, and **Settings → Folders** changes them later. `paths.example.json` shows
   the keys, if you'd rather write the file yourself. It lives with the launcher's settings in
   `%APPDATA%\Skyward`, apart from the code, so updating Skyward never touches them.
2. Build the launcher's art and sound from your own game files. This only needs doing once:

   ```
   python -m skyward.launcher.build_assets
   ```

   Skyward includes no game files. This step takes the fonts, sounds, map, backdrops and emblem from your own
   install, and they stay on your PC, in `%LOCALAPPDATA%\Skyward\assets`.
3. Start it from this folder:

   ```
   python -m skyward.launcher
   ```

   Or run `pip install -e .` once, after which the `skyward` command starts it from anywhere.

To look around first, start it with `--demo`. It shows an invented character, never reads your saves and
never starts the game. It uses the art from step 2 if you've built it, and draws stand-ins otherwise.

## Development

From a clone (the release zips leave out the tests and the development tooling):

```
pip install -r requirements-dev.txt
npm install
git config core.hooksPath .githooks
```

| Check | Command | Runs |
| --- | --- | --- |
| Lint and format | `ruff check .` and `ruff format --check .` | on every commit, and in CI |
| Lint and format the front end | `npm run lint` (ESLint and Prettier; `npm run format` fixes the layout) | on every commit, and in CI |
| Unit tests | `pytest` | on every commit, and in CI |
| Tests against a real install | `pytest -m local` | by hand |
| Launcher self-test | `python tests/selftest.py` | before each merge into `main` (about 10 s) |
| What the launcher shows for your newest save | `python tests/state_snapshot.py`, then `--check` after a change | by hand, around a change that shouldn't alter it |
| README screenshots | `python tests/screenshots.py` | by hand, after a page changes |

The save reader is tested on made-up saves in `tests/data/saves`, written by `tests/esswriter.py`. Each one sits
beside a JSON file of what the reader must take from it (`python -m skyward.saves.ess_dump SAVE.ess` prints the
same for any save). `tests/data/state/demo.json` holds the demo's full `/api/state`. After a deliberate change,
rewrite these with `pytest --update-snapshots` and look over the diff.

The self-test starts a second launcher on port 47399 with `--no-window --dry-launch`, opens it in
headless Edge, and visits every page and flow. A dry launch never starts the game, never writes to
the save folder or the vault, and keeps its own settings file.

### Layout

| Path | Holds |
| --- | --- |
| `skyward/` | The Python package. Run any of its scripts from this folder with `python -m`, e.g. `python -m skyward.saves.save_report` |
| `skyward/paths.py` | Every folder Skyward uses, read from `paths.json` in `%APPDATA%\Skyward` |
| `skyward/detect.py` | Finds Mod Organizer, the game and the saves for the first-run setup |
| `skyward/saves/` | Reading saves (`ess.py`) and plugins (`skydata.py`), with one module per question about a save |
| `skyward/launch/` | Pre-launch checks, the Nexus update check, the file-cache warm-up and the Main menu start (`start_on_save.py`) |
| `skyward/launcher/` | The app: a local HTTP server with a JSON API (`server.py` starts it; `api.py` routes, `loading.py`, `game.py`, `restore.py` and the rest one concern each) and the page (`index.html`, `js/`, `css/`) |
| `skyward/launcher/demo.py` | The `--demo` mode: an invented character in place of your saves, with stand-in art when the game's isn't built |
| `tests/` | Unit tests, the browser self-test and the screenshot script |
| `docs/screenshots/` | The README's screenshots, taken from the demo |
| `CHANGELOG.md` | What changed in each version |

Commit subjects follow `type: summary` (feat, fix, docs, chore, refactor, test, style or ci). `main`
only takes merges.

## Licence

Skyward is released under the MIT License (see `LICENSE`).

Skyward is a fan-made tool, not affiliated with or endorsed by Bethesda Softworks or ZeniMax Media. The Elder
Scrolls, Skyrim and their logos are trademarks of ZeniMax Media Inc. Skyward includes none of the game's files.

## Credits

The Cinzel font is used under the SIL Open Font License (`skyward/launcher/assets/fonts/OFL.txt`).
