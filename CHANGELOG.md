# Changelog

Notable changes to Skyward, in the style of [Keep a Changelog](https://keepachangelog.com): grouped under Added,
Changed, Fixed, Removed, Deprecated and Security, with changes not yet in a version under Unreleased. Versions
follow [Semantic Versioning](https://semver.org); the number lives in `skyward/__init__.py`.

## 0.8.0 (2026-12-10)

### Added
- **Mod updates** in Preparations: every mod with a newer version on Nexus, with an Update button where the newer file has the installed file's name, plus "Update all safe ones" (leaving out new major versions and test versions, which are marked and get a warning). Skyward opens the Nexus pages, waits for Mod Organizer's downloads, asks you to close Mod Organizer, then installs over the old copy: settings you changed are kept and the old copy is saved in a backup folder beside the mods (the last three for each mod). What to do next is shown in large type and in the notice strip; Home and the notice strip say when updates are ready. Play and closing Skyward wait while files are being written. Zips are read directly; .7z and .rar need 7-Zip.
- **The Atlas without xLODGen:** the map is drawn from the game's own terrain LOD when there's none from xLODGen, shaded from the land's heights so hills and valleys stay sharp, and the map icons come from the game's own map art when SkyUI isn't installed (no more plain diamonds). A map missing from an earlier version is built on the next start. xLODGen's terrain LOD still gives the sharper map, with roads and paths.

## 0.7.0 (2026-12-10)

### Added
- The save report's followers section lists followers that use their own follower system (Inigo for now) once you've met them, with what you've given them, and says for every companion whether they're following you, waiting or not with you.
- **Notice strip** in the app's top bar, under the status. It shows a failed check (or else the first warning) and a newer Skyward; click one to open Preparations or the update box.

### Changed
- The app's close button says "Hide to the tray" while Skyrim runs, since that's what it does then; otherwise it closes Skyward.

### Fixed
- The mod update check looks up mods from the old Skyrim site (such as SkyUILib) there, instead of flagging them against an unrelated mod with the same number.

## 0.6.1 (2026-12-09)

### Added
- **Check for updates** in Settings → About asks GitHub straight away, instead of waiting for the daily check.

## 0.6.0 (2026-12-09)

### Added
- A desktop app with a Windows installer (`npx tauri build`): it brings its own copy of the launcher, so Python
  isn't needed, builds the art from your game on its first start, sits in the tray while the game runs, and
  remembers where its window was.
- The self-test can check an installed app (`python tests/selftest.py --installed`).

### Changed
- The release zips leave out the tests, the page's test hooks and the development tooling (a clone has them).

### Fixed
- In the desktop app, the check for mod updates on Nexus no longer hangs until the app quits.

## 0.5.3 (2026-12-07)

### Changed
- Quieter by default: music at 30 and menu sounds at 60 (were 45 and 80). This is for new installs; an existing
  launcher keeps its volumes until you change them or reset the settings.
- The menu sounds are levelled by how loud they sound, not by their loudest peak, when they're built: the
  quest hover can be heard now, and Continue no longer booms over everything. Build them again to hear it
  (`python -m skyward.launcher.build_assets`).
- A test run (`--dry-launch`, the self-test, the unit tests) writes to its own `launcher.dry.log`, as it keeps
  its own settings; `launcher.log` holds only your launcher's.
- The game files are read into Windows' cache once the window has loaded, not at the same moment.

### Fixed
- The window no longer sticks on "press any key" or opens unstyled now and then: while the launcher was busy
  starting up, Windows turned some of the page's files away. The launcher takes them all now, and a page that
  still misses one loads again by itself.
- Starting Skyward while it is already open brings its window to the front (restored if minimised) instead of
  starting a second launcher with a second window. Windows let both use the same port, so requests could also
  go to the wrong one.
- The "Warming game files" progress at the foot of the window shows again.

## 0.5.2 (2026-12-07)

### Added
- Without a map (no terrain LOD from xLODGen) the Atlas says what it needs instead of staying blank, and without
  SkyUI's map art plain diamonds mark the places instead of broken pictures.

### Changed
- `launcher.log` and the screenshot thumbnails live in `%LOCALAPPDATA%\Skyward` with the other caches; the reports
  folder keeps only your records (snapshots, the written log, the save history). They move there by themselves.

### Fixed
- After the first-run setup, the launcher opens instead of showing the setup again (installed from a release
  zip, whose files all share one date, the window kept the setup page for the launcher's address).
- A game without mods (no plugins.txt yet) no longer fails two checks and blocks Continue: it loads only the
  game's own files, and the checks say so.
- A save with no real save time no longer costs every Chronicle session its screenshots.

## 0.5.1 (2026-12-07)

### Fixed
- The update checks (a newer Skyward on GitHub, mod updates on Nexus) work on PCs where Python couldn't check
  the site's certificate: they ask through Windows' own curl instead of failing quietly.

## 0.5.0 (2026-12-07)

### Added
- Mod Organizer is optional: untick "I use Mod Organizer" in the setup when your mods go straight into the
  game's Data folder. Skyward then reads the game's own plugin list, starts SKSE (or the game itself) from the
  game folder, and leaves out what needs Mod Organizer (profiles, the mod-update check, Open Mod Organizer).
- Without SKSE installed, Preparations says so instead of waiting for its log.
- Before your first save, the launcher is ready for a new game: it checks the setup and offers New game, and
  Progress, Journal, Atlas and Chronicle say they fill in after your first save. Before, nothing loaded.
- Settings → About: the version, the licence and where the art comes from.
- When a newer Skyward is out on GitHub, a line under the menu says so and opens its page. It asks once a day;
  Settings → "Look for Skyward updates" turns it off.

### Changed
- The README says that Skyward isn't affiliated with Bethesda and includes none of the game's files.

### Fixed
- Files in Mod Organizer's overwrite folder now win over every mod, as they do in the game; before, the save
  tools looked there after the mods.
- A save with no real save time no longer stops the Chronicle from loading.
- The window's icon keeps the emblem's shape; Windows used to stretch it sideways on the taskbar.
- The libraries Skyward needs (Pillow, numpy, fontTools) are listed in `requirements.txt` and installed by
  `pip install .`, which also takes the setup page along now; the README says to install them, and ffmpeg.

## 0.4.0 (2026-12-07)

### Added
- First-run setup: Skyward finds Mod Organizer (portable or a global instance), the game (Steam or GOG),
  the profile and its save folder, and asks you to check them and choose a backup folder. Each folder has
  a Browse button. Settings → Folders opens it again; saving restarts the launcher in the same window.
- The dragon emblem is built from your game too (the main menu's 3D logo, seen from the front), so a new
  install shows it on the intro and beside the menu.
- Save backups can be turned off, in the setup or in Settings. The Vault's own button still backs up when
  asked, and a restore still keeps your current saves first.

### Changed
- No folders fixed to one PC: whatever `paths.json` leaves out is looked for instead. Saves are read from
  the game's own folder under Documents (where Windows really keeps it) when the profile doesn't keep its
  own, and the profile defaults to the first there is when there's no "Default".
- The folders, settings and the mod-update cache live in `%APPDATA%\Skyward` instead of beside the code, so
  replacing or updating Skyward's folder keeps them. Ones already beside the code move there on the next start.
- The art and sound built from your game, and the window's own browser data, live in `%LOCALAPPDATA%\Skyward`
  (this PC's, and rebuilt if lost). They move there by themselves; the window keeps its size.
- Without the emblem or the fog built, the launcher draws plain ones instead of leaving gaps.
- The Chronicle's "Open the written log" appears only once there is a log, after your first recorded session.

### Fixed
- Launching uses whichever Mod Organizer executable runs SKSE, whatever it is called (then the game itself),
  instead of expecting one named "SKSE".

## 0.3.0 (2026-12-07)

### Added
- `python -m skyward.saves.ess_dump SAVE.ess`: everything the save reader takes from a save, as JSON.
- Tests on made-up saves (all three compressions, an older format), stored with what the reader must make of
  each; a stored copy of the demo's `/api/state`; and `tests/state_snapshot.py`, which keeps what the launcher
  shows for your newest save and checks later that it hasn't changed.

### Changed
- The launcher is lighter while its window is minimised or hidden: the smoke and other animations hold still,
  the backdrop stays put and it checks for news less often, catching up as soon as it is shown again.
- The Atlas map (over a megabyte) loads the first time the Atlas opens, not at start-up.
- With Close after launch off, the launcher now rests behind the game on a small "Skyrim is running" page
  instead of the full one, and comes back by itself, with the recap, when the game closes. Saves are still
  backed up as you play.

## 0.2.0 (2026-12-06)

### Added
- Settings → Launching → **Mod Organizer profile**: choose which MO2 profile you play. The game starts
  with its mods, and the launcher reads, checks and backs up its saves (each profile has its own folder in
  the vault). Profiles come from MO2 itself; Default stays the default.
- **Main menu**, under Continue: starts the game at its main menu without loading a save. The launcher holds
  Start On Save's skip key for you (F24 for that one launch, so Shift stays free) and puts its INI back as soon
  as the game has read it.

### Changed
- The launcher's JavaScript and CSS are now checked with ESLint and laid out with Prettier, on every commit
  and in CI, like the Python code with ruff.

### Fixed
- A request that failed inside the launcher (a backup, a restore, opening a folder) now shows what went wrong
  and writes the details to `launcher.log`; before, the button did nothing and left no trace.
- Problems that were skipped without a word (the last backup on quitting, game archives that can't be read,
  places the Atlas can't put in a hold) are now noted in `launcher.log`.
- A test run of the launcher (`--dry-launch`) no longer copies saves into the vault or deletes orphaned
  co-saves while it runs the checks; it only looks.

## 0.1.0 (2026-12-03)

The first version.

### Added
- **Home**: your character, your last session and what's next, with a Continue button that starts the game
  through Mod Organizer and SKSE.
- **Preparations**: checks for missing masters, plugins that changed since your save, SKSE plugins that
  failed to load, recent crashes, save bloat and mod updates on Nexus.
- **Progress**: skills on the real perk trees, plus collections and deeds.
- **Journal**: active quests and where they lead.
- **Atlas**: every place you've found and cleared, on the game's map.
- **Chronicle**: a diary of each play session, with its screenshots.
- **Vault**: save backups on another drive while you play, and restores, with a warning before restoring a
  save whose plugins won't load.
- Art and sound built once from your own game files (`python -m skyward.launcher.build_assets`); none are
  included.
- A demo mode (`--demo`) with an invented character, for a look around without your saves.
- `--version`.
- MIT licence.
