# Changelog

Notable changes to Skyward. Versions follow [Semantic Versioning](https://semver.org); the number lives in
`skyward/__init__.py`.

## Unreleased

### Changed
- Stricter lint rules: clearer short names, and every `zip()` says whether its inputs must match.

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
