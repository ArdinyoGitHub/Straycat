"""Finds Windows games in a folder of non-store games. Read only."""

import os
import re

# Not games: uninstallers, dependency installers, crash reporters, helper tools
JUNK = re.compile(
    r"unins|uninstall|crashhandler|redist|vcredist|dxwebsetup|dxsetup|dotnet|oalinst|prereq|cleanup|touchup|"
    r"activation|proxyinstaller|editor|dump|^(fxc|cgc|rc)\.exe$|_winsv|webhelper|configurator|autorun|quicksfv|zsync|^pythonw?\.exe$|createdump|compiler|chordpro",
    re.I,
)
JUNK_DIRS = {"_redist", "redist", "__installer", "directx", "engine", "lib", "md5", "windows", "dosdevices", "drive_c"}
INSTALLER = re.compile(r"^setup([_.-]|\.exe$)|[_-]setup\.exe$", re.I)
SITE_TAGS = re.compile(r"[-_. ]*(oyunindir(vip|\.vip|\.club)?|-P2P|C3-84.*$)", re.I)
VERSION = re.compile(r"[-_. ]+(v\.?\d[\w.-]*|build[\d.]+|\d{6,}).*$", re.I)


def clean_title(name):
    name = VERSION.sub("", SITE_TAGS.sub("", name))
    return re.sub(r"[._]+", " ", name).strip(" -")


def key(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def title_for_exe(exe):
    """A game name guessed from the folder of 'exe', skipping folders like Bin32."""
    folder = os.path.dirname(exe)
    while re.fullmatch(r"(bin|binaries|win|x)?(32|64|86)?", os.path.basename(folder), re.I) and folder != "/":
        folder = os.path.dirname(folder)
    return clean_title(os.path.basename(folder)) or clean_title(os.path.basename(exe)[:-4])


def find_exes(top):
    for root, dirs, files in os.walk(top):
        depth = os.path.relpath(root, top).count(os.sep)
        dirs[:] = [d for d in dirs if d.lower() not in JUNK_DIRS and depth < 4]
        for f in files:
            if f.lower().endswith(".exe") and not JUNK.search(f) and not f.lower().endswith("-sck.exe"):
                yield os.path.join(root, f)


def is_unity(exe):
    return os.path.isdir(exe[:-4] + "_Data")


# Result kinds: a confident match, one to check by hand, an installer, nothing runnable
GAME, CHECK, INSTALLER_ONLY, NOTHING = "game", "check", "installer", "none"


def scan_folder(top):
    """Returns a list of (kind, title, exe, other_exes) for one game folder."""
    name = os.path.basename(top)
    exes = list(find_exes(top))
    if not exes:
        return [(NOTHING, clean_title(name), None, [])]
    games = [e for e in exes if not INSTALLER.search(os.path.basename(e))]
    if not games:
        return [(INSTALLER_ONLY, clean_title(name), exes[0], exes[1:])]

    # One folder can hold several Unity games, each with its own _Data folder
    unity = [e for e in games if is_unity(e)]
    if len(unity) > 1:
        return [(GAME, os.path.basename(e)[:-4], e, []) for e in unity]

    def score(exe):
        stem = key(os.path.basename(exe)[:-4])
        folder = key(clean_title(name))
        match = 2 if stem == folder else int(len(stem) >= 4 and (stem in folder or folder in stem))
        depth = os.path.relpath(exe, top).count(os.sep)
        return (match, is_unity(exe), -depth, os.path.getsize(exe))

    games.sort(key=score, reverse=True)
    best = games[0]
    # A pick based only on size or depth needs the user's confirmation
    generic = os.path.basename(best).lower() in ("nw.exe", "game.exe", "launcher.exe")
    sure = not generic and (len(games) == 1 or is_unity(best) or score(best)[0] > 0)
    # An exe named after its own subfolder is a separate game put inside this one
    nested = [
        e for e in games[1:]
        if os.path.dirname(e) != top
        and key(os.path.basename(e)[:-4]) == key(os.path.basename(os.path.dirname(os.path.dirname(e))))
        and key(os.path.basename(e)[:-4]) != key(os.path.basename(best)[:-4])
    ]
    others = [e for e in games[1:] if e not in nested]
    found = [(GAME if sure else CHECK, clean_title(name), best, others)]
    return found + [(CHECK, os.path.basename(e)[:-4], e, []) for e in nested]
