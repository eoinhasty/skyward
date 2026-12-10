r"""Update installed Mod Organizer mods to their newest Nexus file, in place (the Update button in Preparations).

1. For each mod: its meta.ini (Nexus site, mod id, installed file id) and the newest file with the installed
   file's name (update_check.target).
2. Downloads: the Nexus file pages are opened in the browser a few at a time (".../mods/<id>?tab=files&
   file_id=<fid>&nmm=1"); the user clicks the mod-manager button and Mod Organizer downloads the file. A file
   already in the downloads folder is used as it is.
3. Mod Organizer must be closed to install (it rewrites meta.ini and modlist.txt on exit).
4. Installs over the old copy without the old installer choices: every file in the mod folder is found again
   in the new archive, under the same option folder the old archive had it in. Settings files (.ini .json
   .toml .yaml) that differ from the old archive's copy were changed by the user and are kept (without the
   old archive: kept whenever they differ from the new one). Files the author dropped are removed; files
   nobody shipped are kept. New files in the same option folders are added, unless the archive has an
   installer (then they may be options, and are listed instead). The old mod folder is copied to
   <MO2>\backup-<date>-update\<mod> first (the newest three per mod are kept); meta.ini gets the new version,
   file and file id.
"""

import configparser
import datetime
import filecmp
import os
import re
import shutil
import subprocess
import tempfile
import zipfile

from .. import paths
from . import update_check

URL = "https://www.nexusmods.com/%s/mods/%s?tab=files&file_id=%s&nmm=1"
CONFIG = (".ini", ".json", ".toml", ".yaml", ".yml")
KEEP_BACKUPS = 3  # update backups kept per mod (backup-<date>-update\<mod>), newest first


class UpdateError(Exception):
    """A mod that can't be updated here; the message says why, for the page."""


def downloads_dir():
    """Mod Organizer's downloads folder: its own setting in ModOrganizer.ini, else paths' (MO2\\downloads)."""
    cp = configparser.RawConfigParser(strict=False)
    try:
        cp.read(paths.mo2_ini(), encoding="utf-8-sig")
        d = cp.get("Settings", "download_directory", fallback="").strip()
    except (configparser.Error, OSError):
        d = ""
    if d and not d.startswith("@"):
        d = os.path.normpath(d.replace("%BASE_DIR%", paths.MO2))
        if os.path.isdir(d):
            return d
    return paths.DOWNLOADS


def sevenzip():
    """7-Zip's 7z.exe, or None. Only needed for .7z and .rar archives (zips are read directly)."""
    for p in (
        paths.SEVENZIP,
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "7-Zip", "7z.exe"),
        os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "7-Zip", "7z.exe"),
    ):
        if p and os.path.isfile(p):
            return p
    return None


def flags(old, new):
    """["major"] when the first number changes (1.9 -> 2.0), ["beta"] for alpha/beta/rc versions."""

    def first(v):
        m = re.match(r"\D*(\d+)", v or "")
        return int(m.group(1)) if m else None

    out = []
    if first(old) != first(new):
        out.append("major")
    if re.search(r"alpha|beta|rc\d", new or "", re.I):
        out.append("beta")
    return out


class Job:
    """One mod to update. files: the mod's Nexus files (asked for when not given; tests pass their own)."""

    def __init__(self, name, fileid=None, files=None):
        self.name = name
        self.dir = os.path.join(paths.MODS, name)
        meta = update_check.read_meta(self.dir)
        if meta is None:
            raise UpdateError("no meta.ini in its mod folder")
        self.domain, self.modid, self.old_version, self.old_fid, self.old_archive = meta
        if self.modid <= 0:
            raise UpdateError("not from Nexus")
        if files is None:
            files = update_check.mod_files(self.domain, self.modid)
        if fileid:
            new = next((f for f in files if f["fileId"] == fileid), None)
        else:
            new = update_check.target(files, self.old_fid)
        if new is None:
            raise UpdateError("no newer file with the installed file's name")
        self.fid, self.version, self.file_name = new["fileId"], new["version"], new["name"]
        self.flags = flags(self.old_version, self.version)
        self.archive = None
        self.options = []

    def url(self):
        return URL % (self.domain, self.modid, self.fid)

    def label(self):
        return "%s %s -> %s" % (self.name, self.old_version, self.version)


# ------------------------------------------------------------------ downloads
def downloaded(job, folder=None):
    """The finished archive in the downloads folder whose .meta names this mod and file id, or None."""
    folder = folder or downloads_dir()
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    for n in names:
        if not n.endswith(".meta"):
            continue
        arch = os.path.join(folder, n[:-5])
        # while downloading, Mod Organizer keeps "<archive>.unfinished" with its own .meta beside it
        if arch.endswith(".unfinished") or not os.path.isfile(arch) or os.path.exists(arch + ".unfinished"):
            continue
        try:
            txt = open(os.path.join(folder, n), encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        if re.search(r"^modID=%d$" % job.modid, txt, re.M | re.I) and re.search(
            r"^fileID=%d$" % job.fid, txt, re.M | re.I
        ):
            return arch
    return None


# ------------------------------------------------------------------ plan
def extract(archive):
    """Unpack into a new temp folder -> its path. Zips directly; .7z and .rar need 7-Zip."""
    tmp = tempfile.mkdtemp(prefix="skyward_modupd_")
    try:
        if zipfile.is_zipfile(archive):
            with zipfile.ZipFile(archive) as z:
                for info in z.infolist():
                    out = os.path.realpath(os.path.join(tmp, info.filename))
                    if not out.startswith(os.path.realpath(tmp) + os.sep):  # no paths out of the folder
                        raise UpdateError("unsafe path in %s" % os.path.basename(archive))
                z.extractall(tmp)
            return tmp
        exe = sevenzip()
        if not exe:
            raise UpdateError("needs 7-Zip to open %s (7-zip.org)" % os.path.basename(archive))
        r = subprocess.run(
            [exe, "x", "-y", "-o" + tmp, archive],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if r.returncode != 0:
            raise UpdateError("7-Zip could not open %s" % os.path.basename(archive))
        return tmp
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def tree(root):
    """{relative path with / : full path} for every file under root."""
    out = {}
    for dp, _, fns in os.walk(root):
        for fn in fns:
            full = os.path.join(dp, fn)
            out[os.path.relpath(full, root).replace("\\", "/")] = full
    return out


def where(rel, files):
    """Prefixes (option folders) under which files (an archive's tree) holds rel: {prefix: full path}."""
    low = rel.lower()
    out = {}
    for a, full in files.items():
        al = a.lower()
        if al == low or al.endswith("/" + low):
            out[a[: len(a) - len(rel)]] = full
    return out


class Plan:
    def __init__(self):
        self.copy = []  # (source in the new archive, path in the mod folder)
        self.kept = []  # settings the user changed
        self.removed = []  # dropped by the author
        self.unknown = []  # in neither archive: kept
        self.problems = []
        self.options = []  # new files behind an installer: not added
        self.temps = []

    def cleanup(self):
        for t in self.temps:
            shutil.rmtree(t, ignore_errors=True)


def plan(job, folder=None):
    """What installing job.archive over the mod folder would do -> Plan (call .cleanup() when done)."""
    folder = folder or downloads_dir()
    p = Plan()
    try:
        new_dir = extract(job.archive)
        p.temps.append(new_dir)
        old_path = os.path.join(folder, job.old_archive) if job.old_archive else ""
        old_dir = extract(old_path) if os.path.isfile(old_path) else None
        if old_dir:
            p.temps.append(old_dir)
    except BaseException:
        p.cleanup()
        raise
    new, old = tree(new_dir), (tree(old_dir) if old_dir else {})
    mine = {r: f for r, f in tree(job.dir).items() if r.lower() != "meta.ini"}
    used = {}
    for rel, full in sorted(mine.items()):
        base = rel[:-9] if rel.endswith(".mohidden") else rel
        old_at = where(base, old)
        # the option folder the old install took it from: the old archive's byte-identical copy
        same = [q for q, f in old_at.items() if filecmp.cmp(f, full, shallow=False)]
        new_at = where(base, new)
        if not new_at:
            (p.removed if old_at else p.unknown).append(rel)
            continue
        pick = [q for q in (same or list(old_at)) if q in new_at]
        if len(pick) != 1:
            pick = [q for q in new_at if q in used] or list(new_at)
        if len(pick) != 1:
            p.problems.append("%s is in several option folders of the new file" % rel)
            continue
        used[pick[0]] = used.get(pick[0], 0) + 1
        if base.lower().endswith(CONFIG):
            if old_dir is not None and old_at and not same:
                p.kept.append(rel)  # differs from what the old archive shipped: the user's settings
                continue
            if old_dir is None and not filecmp.cmp(new_at[pick[0]], full, shallow=False):
                p.kept.append(rel)  # no old archive to tell: keep the user's copy
                continue
        p.copy.append((new_at[pick[0]], rel))
    # new files the update adds in the same option folders (not the installer's own files, not readmes)
    have = {r.lower().removesuffix(".mohidden") for r in mine}
    old_keys = {k.lower() for k in old}
    fomod = any(k.lower().endswith("fomod/moduleconfig.xml") for k in new)
    for a, full in sorted(new.items()):
        for q in used:
            if a.lower().startswith(q.lower()):
                rel = a[len(q) :]
                low = rel.lower()
                if (
                    low in have
                    or low.startswith("fomod/")
                    or ("/" not in low and not low.endswith((".esp", ".esm", ".esl", ".bsa", ".ini")))
                ):
                    continue
                if a.lower() not in old_keys:  # the old archive didn't ship it: new in this version
                    if fomod:  # behind an installer a new file may be an option (variants, other mods' patches)
                        p.options.append(rel)
                    else:
                        p.copy.append((full, rel))
                break
    return p


def set_meta(job):
    path = os.path.join(job.dir, "meta.ini")
    txt = open(path, encoding="utf-8-sig").read()
    for key, val in (
        ("version", job.version),
        ("newestVersion", job.version),
        ("installationFile", os.path.basename(job.archive)),
    ):
        txt = re.sub(r"^%s=.*$" % key, lambda m, k=key, v=val: "%s=%s" % (k, v), txt, flags=re.M)
    txt = re.sub(r"^(\d+\\fileid)=.*$", lambda m: "%s=%d" % (m.group(1), job.fid), txt, flags=re.M)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(txt)


def mark_installed(archive):
    """installed=true in the download's .meta, so Mod Organizer's Downloads tab shows it as installed."""
    meta = archive + ".meta"
    if not os.path.exists(meta):
        return
    txt = open(meta, encoding="utf-8", errors="replace").read()
    if re.search(r"^installed=", txt, re.M):
        txt = re.sub(r"^installed=.*$", "installed=true", txt, flags=re.M)
    else:
        txt = txt.replace("[General]\n", "[General]\ninstalled=true\n", 1)
    txt = re.sub(r"^uninstalled=.*$", "uninstalled=false", txt, flags=re.M)
    with open(meta, "w", encoding="utf-8") as f:
        f.write(txt)


def backup_dir(job, today=None):
    day = (today or datetime.date.today()).strftime("%Y%m%d")
    return os.path.join(os.path.dirname(paths.MODS), "backup-%s-update" % day, job.name)


def prune_backups(name, keep=KEEP_BACKUPS):
    """Keep only the newest <keep> update backups of one mod; date folders left empty go too.
    -> the folders removed."""
    root = os.path.dirname(paths.MODS)
    try:
        days = sorted((d for d in os.listdir(root) if re.fullmatch(r"backup-\d{8}-update", d)), reverse=True)
    except OSError:
        return []
    mine = [os.path.join(root, d, name) for d in days if os.path.isdir(os.path.join(root, d, name))]
    removed = []
    for old in mine[keep:]:
        shutil.rmtree(old, ignore_errors=True)
        removed.append(old)
        day = os.path.dirname(old)
        if os.path.isdir(day) and not os.listdir(day):
            os.rmdir(day)
    return removed


def apply(job, p):
    """Install the plan over the mod folder, after a copy of the old folder -> the backup folder."""
    if p.problems:
        raise UpdateError(p.problems[0])
    bdir = backup_dir(job)
    if not os.path.exists(bdir):
        shutil.copytree(job.dir, bdir)
        prune_backups(job.name)
    for src, rel in p.copy:
        out = os.path.join(job.dir, *rel.split("/"))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        shutil.copy2(src, out)
    for rel in p.removed:
        os.remove(os.path.join(job.dir, *rel.split("/")))
    set_meta(job)
    mark_installed(job.archive)
    return bdir
