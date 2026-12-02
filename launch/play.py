r"""Play Skyrim: preflight (with save backup and co-save cleanup), then start the game through MO2 (SKSE, Default profile).

Outcome:
  FAIL lines      -> doesn't launch; the window stays open so you can read why
  warnings only   -> asks before launching
  all clear       -> launches after a 5 s countdown (Ctrl+C cancels)
If the game is already running it only backs up the saves. --dry-run does everything but start the game."""

import os
import subprocess
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the tools folder
import paths  # noqa: E402

PROFILE = "Default"
DRY_RUN = "--dry-run" in sys.argv  # everything except actually starting the game (for testing)
GOLD, DIM, GREEN, YELLOW, RED, BOLD, RESET = (
    "\x1b[38;5;179m",
    "\x1b[90m",
    "\x1b[32;1m",
    "\x1b[33;1m",
    "\x1b[31;1m",
    "\x1b[1m",
    "\x1b[0m",
)
RULE = DIM + "  " + "─" * 96 + RESET


def pause(msg="Press Enter to close."):
    try:
        input("\n  " + DIM + msg + RESET)
    except (EOFError, KeyboardInterrupt):
        pass


def banner():
    print()
    print("  " + GOLD + BOLD + "P L A Y   S K Y R I M" + RESET + DIM + "   checks, save backup, then the game" + RESET)
    print(RULE)


def character(s):
    """Header lines for preflight: who you're about to play."""
    import save_report as sr

    h = s.header
    played = sr.playtime(h["game_time"]).rsplit(" ", 1)[0]  # drop the seconds
    yield "  %s%s%s   level %d %s   %s%s played, last in %s%s" % (
        BOLD,
        h["name"],
        RESET,
        h["level"],
        h["race"].replace("Race", ""),
        DIM,
        played,
        h["location"],
        RESET,
    )
    yield RULE


def mo2_profile():
    """Profile MO2 opens with (selected_profile in ModOrganizer.ini)."""
    try:
        for line in open(os.path.join(paths.MO2, "ModOrganizer.ini"), encoding="utf-8"):
            if line.startswith("selected_profile="):
                return line.split("=", 1)[1].strip().replace("@ByteArray(", "").rstrip(")")
    except OSError:
        pass
    return None


def launch():
    if DRY_RUN:
        print("\n  " + DIM + "(dry run: would start ModOrganizer.exe -p %s moshortcut://:SKSE now)" % PROFILE + RESET)
        pause()
        return
    if paths.is_running("ModOrganizer.exe") and mo2_profile() != PROFILE:
        print(
            "\n  "
            + YELLOW
            + "MO2 is open on the '%s' profile" % mo2_profile()
            + RESET
            + " - switch it to %s (or close MO2) and run Play again." % PROFILE
        )
        pause()
        return
    subprocess.Popen(
        [os.path.join(paths.MO2, "ModOrganizer.exe"), "-p", PROFILE, "moshortcut://:SKSE"],
        cwd=paths.MO2,
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    print("\n  " + GREEN + "Starting Skyrim" + RESET + DIM + " through MO2 (SKSE, %s profile)" % PROFILE + RESET)
    time.sleep(3)


def main():
    os.system("")  # switch the console to ANSI colour mode
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    os.system("title Play Skyrim")
    banner()
    if paths.is_running("SkyrimSE.exe"):
        import save_backup

        copied, _ = save_backup.backup(PROFILE)
        print(
            "  Skyrim is already running - backed up %s%d new save(s)%s to %s."
            % (BOLD, len(copied), RESET, save_backup.dest_dir(PROFILE))
        )
        pause()
        return
    import preflight

    counts = preflight.run(fix=True, color=True, header=character)
    if counts["FAIL"]:
        print("\n  " + RED + "Not launching" + RESET + ": fix the FAIL line(s) above first.")
        pause()
        return
    if counts["WARN"]:
        try:
            answer = input("\n  " + YELLOW + "Warnings above." + RESET + " Launch anyway? [Y/n] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return
        if answer in ("", "y", "yes"):
            launch()
        return
    print()
    try:
        for n in range(5, 0, -1):
            print(
                "\r  " + GREEN + "Launching in %d" % n + RESET + DIM + "   Ctrl+C cancels " + RESET, end="", flush=True
            )
            time.sleep(1)
        print("\r" + " " * 60 + "\r", end="")
    except KeyboardInterrupt:
        print("\n  Cancelled.")
        pause()
        return
    launch()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        pause("Something went wrong (above). Press Enter to close.")
