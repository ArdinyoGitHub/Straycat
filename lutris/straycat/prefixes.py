"""Where games keep their Wine prefixes: one each, a shared one, or another game's."""

import os

from lutris import settings
from lutris.straycat import library
from lutris.util.game_finder import is_excluded_dir, is_excluded_exe

ROOT_SETTING = "straycat_prefix_root"


def used() -> dict:
    """Prefix path -> names of the library games using it."""
    result: dict = {}
    for name, _exe, prefix in library.library_games():
        if prefix:
            result.setdefault(os.path.normpath(os.path.expanduser(prefix)), []).append(name)
    return result


def _most_shared(prefixes) -> str | None:
    shared_by_several = [p for p in prefixes if len(prefixes[p]) > 1]
    return max(shared_by_several, key=lambda p: len(prefixes[p]), default=None)


def root() -> str:
    """The folder holding Straycat's prefixes. By default it sits beside the prefix the
    library already shares, so it lands on the same drive."""
    chosen = settings.read_setting(ROOT_SETTING)
    if chosen:
        return chosen
    common = library.common_prefix(library.library_games())
    if common:
        return os.path.join(os.path.dirname(os.path.normpath(common)), "straycat-prefixes")
    return os.path.expanduser("~/Games/straycat-prefixes")


def set_root(path: str) -> None:
    settings.write_setting(ROOT_SETTING, os.path.normpath(path))


def shared() -> str:
    return _most_shared(used()) or os.path.join(root(), "shared")


def separate(slug: str) -> str:
    """A prefix of its own for one game. A leftover folder of the same name is reused,
    since it may hold the saves of a game that was removed and added again."""
    taken = used()
    path = os.path.join(root(), slug or "game")
    number = 2
    while path in taken:
        path = os.path.join(root(), "%s-%d" % (slug or "game", number))
        number += 1
    return path


def find_installed_exe(prefix: str, slug: str, since: float) -> str:
    """The likeliest game executable that a setup program put into 'prefix' after 'since'."""
    drive = os.path.join(prefix, "drive_c")
    found = []
    for base, _dirs, files in os.walk(drive):
        if is_excluded_dir(os.path.relpath(base, drive)):
            continue
        for name in files:
            path = os.path.join(base, name)
            if not name.lower().endswith(".exe") or is_excluded_exe(name) or os.path.islink(path):
                continue
            info = os.stat(path)
            if info.st_ctime >= since:  # ctime: installers keep the original modification time
                wanted = slug.replace("-", "")
                matches = bool(wanted) and wanted in "".join(c for c in path.lower() if c.isalnum())
                found.append((matches, info.st_size, path))
    return max(found)[2] if found else ""
