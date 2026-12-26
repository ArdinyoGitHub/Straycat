"""Adds scanned non-store games to the library."""

import os
from collections import Counter
from dataclasses import dataclass, field

from lutris.config import LutrisConfig, write_game_config
from lutris.database.games import add_game, get_games
from lutris.straycat import scanner
from lutris.util.strings import slugify


@dataclass
class Candidate:
    kind: str
    title: str
    folder: str
    exe: str | None
    exes: list = field(default_factory=list)
    in_library: str | None = None  # name of the library game using one of these exes
    duplicate_of: str | None = None  # earlier folder with the same title

    @property
    def selected_by_default(self) -> bool:
        return self.kind == scanner.GAME and not self.in_library and not self.duplicate_of


def library_games() -> list:
    """(name, exe, prefix) of every Wine game already in the library."""
    result = []
    for game in get_games(filters={"runner": "wine"}):
        if not game["configpath"]:
            continue
        config = LutrisConfig(runner_slug="wine", game_config_id=game["configpath"]).game_config
        result.append((game["name"], config.get("exe"), config.get("prefix")))
    return result


def common_prefix(games) -> str | None:
    prefixes = Counter(prefix for _name, _exe, prefix in games if prefix)
    return prefixes.most_common(1)[0][0] if prefixes else None


def scan_library(top: str) -> list:
    """Scans each subfolder of 'top' and returns the Candidates found."""
    existing = {os.path.realpath(exe): name for name, exe, _prefix in library_games() if exe}
    seen: dict[str, str] = {}
    candidates = []
    for entry in sorted(os.scandir(top), key=lambda e: e.name.lower()):
        if not entry.is_dir() or entry.name == "straycat-media":
            continue
        for kind, title, exe, others in scanner.scan_folder(entry.path):
            exes = [exe] + others if exe else []
            in_library = next((existing[p] for p in map(os.path.realpath, exes) if p in existing), None)
            candidates.append(
                Candidate(kind, title, entry.path, exe, exes, in_library, seen.get(scanner.key(title)))
            )
            seen.setdefault(scanner.key(title), entry.name)
    return candidates


def prepare_prefix(prefix: str) -> None:
    """Creates the Wine prefix folder; Proton refuses one owned by someone else."""
    os.makedirs(prefix, exist_ok=True)
    if os.stat(prefix).st_uid != os.getuid():
        raise PermissionError(prefix)


def add_local_game(title: str, exe: str, prefix: str) -> str:
    """Adds one Wine game and returns its slug."""
    slug = slugify(title)
    configpath = write_game_config(slug, {"game": {"exe": exe, "prefix": prefix}, "wine": {}})
    add_game(
        name=title,
        slug=slug,
        runner="wine",
        directory=os.path.dirname(exe),
        configpath=configpath,
        installed=1,
    )
    return slug
