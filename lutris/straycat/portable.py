"""A library file kept beside the games, so a fresh system can restore everything at once.

Paths on the games drive are stored relative to the games folder. Saves live in the
Wine prefix and are not part of this file.
"""

import json
import os
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field

from lutris import settings
from lutris.config import LutrisConfig, write_game_config
from lutris.database import categories as categories_db
from lutris.database.games import add_game, get_games
from lutris.services.lutris import LutrisBanner, LutrisCoverart, LutrisIcon
from lutris.straycat import prefixes
from lutris.straycat.library import prepare_prefix
from lutris.util.log import logger
from lutris.util.yaml import read_yaml_from_file

FILE_NAME = "straycat-library.json"
MEDIA_DIR = "straycat-media"
LINK_SETTING = "straycat_library_folder"
FORMAT = 1
RUNNERS = ("wine", "linux")
GAME_FIELDS = ("name", "slug", "runner", "sortname", "year", "platform", "playtime", "lastplayed")
MEDIA_TYPES = {"banner": LutrisBanner, "icon": LutrisIcon, "coverart": LutrisCoverart}
TOKEN = "@games/"


def library_path(folder: str) -> str:
    return os.path.join(folder, FILE_NAME)


def _drive_root(folder: str) -> str:
    """The mount point holding the games; paths below it are stored relative."""
    path = os.path.realpath(folder)
    while not os.path.ismount(path):
        path = os.path.dirname(path)
    if path in ("/", "/home"):
        return os.path.dirname(os.path.realpath(folder))
    return path


def _pack(value, folder, root):
    """Rewrites absolute paths in a config value into portable ones."""
    if isinstance(value, dict):
        return {key: _pack(item, folder, root) for key, item in value.items()}
    if isinstance(value, list):
        return [_pack(item, folder, root) for item in value]
    if isinstance(value, str) and os.path.isabs(value):
        if value == root or value.startswith(root + os.sep):
            return TOKEN + os.path.relpath(value, folder)
        home = os.path.expanduser("~")
        if value.startswith(home + os.sep):
            return "~" + value[len(home) :]
    return value


def _unpack(value, folder):
    if isinstance(value, dict):
        return {key: _unpack(item, folder) for key, item in value.items()}
    if isinstance(value, list):
        return [_unpack(item, folder) for item in value]
    if isinstance(value, str):
        if value.startswith(TOKEN):
            return os.path.normpath(os.path.join(folder, value[len(TOKEN) :]))
        if value.startswith("~/"):
            return os.path.expanduser(value)
    return value


def read(folder: str) -> dict | None:
    """The saved library in 'folder', or None if there is none."""
    try:
        with open(library_path(folder), encoding="utf-8") as library_file:
            data = json.load(library_file)
    except FileNotFoundError:
        return None
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("Unsupported library file: %s" % library_path(folder))
    return data


def _config_of(game) -> dict:
    path = os.path.join(settings.CONFIG_DIR, "games/%s.yml" % game["configpath"])
    return read_yaml_from_file(path) or {}


def _local_games() -> list:
    return [g for g in get_games() if g["runner"] in RUNNERS and g["configpath"] and not g["service"]]


def _entries(folder, root, media_dir) -> list:
    """The local games as saved entries; their pictures are copied into 'media_dir'."""
    entries = []
    for game in _local_games():
        config = _config_of(game)
        if not config.get("game", {}).get("exe"):
            continue
        entry = {key: game[key] for key in GAME_FIELDS if game.get(key) not in (None, "")}
        entry["config"] = _pack(config, folder, root)
        entry["categories"] = sorted(categories_db.get_categories_in_game(game["id"]))
        entry["media"] = []
        for kind, media_type in MEDIA_TYPES.items():
            for media in media_type().get_possible_media_paths(game["slug"]):
                if media.exists:
                    name = kind + "-" + os.path.basename(media.path)
                    os.makedirs(media_dir, exist_ok=True)
                    shutil.copyfile(media.path, os.path.join(media_dir, name))
                    entry["media"].append(name)
                    break
        entries.append(entry)
    return entries


def _document(folder, root, entries) -> dict:
    return {
        "format": FORMAT,
        "wine": _pack(dict(LutrisConfig(runner_slug="wine").raw_runner_config), folder, root),
        "prefix_root": _pack(prefixes.root(), folder, root),
        "games": sorted(entries, key=lambda e: e["name"].lower()),
    }


def export_zip(path: str, games_folder: str | None = None) -> int:
    """Writes the library and its pictures into one .zip and returns how many games it holds."""
    folder = os.path.realpath(games_folder or os.path.expanduser("~"))
    root = _drive_root(folder)
    with tempfile.TemporaryDirectory() as media_dir:
        entries = _entries(folder, root, media_dir)
        data = _document(folder, root, entries)
        data["games_folder"] = folder  # what "@games/" meant when the file was written
        part = path + ".tmp"
        try:
            with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(FILE_NAME, json.dumps(data, indent=2, ensure_ascii=False))
                for name in os.listdir(media_dir):
                    archive.write(os.path.join(media_dir, name), "%s/%s" % (MEDIA_DIR, name))
            os.replace(part, path)
        finally:
            if os.path.exists(part):
                os.remove(part)
    return len(entries)


def read_zip(path: str) -> dict:
    with zipfile.ZipFile(path) as archive:
        if FILE_NAME not in archive.namelist():
            raise ValueError("Not a Straycat library file: %s" % path)
        data = json.loads(archive.read(FILE_NAME).decode("utf-8"))
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("Unsupported library file: %s" % path)
    return data


def save(folder: str) -> int:
    """Writes the library file and returns how many games it holds."""
    folder = os.path.realpath(folder)
    root = _drive_root(folder)
    entries = _entries(folder, root, os.path.join(folder, MEDIA_DIR))

    # Keep saved games whose files are absent right now (unplugged drive, failed restore).
    # A file this installation never saved or restored is merged, keeping all its games.
    linked = settings.read_setting(LINK_SETTING) == folder
    saved_exes = {entry["config"]["game"]["exe"] for entry in entries}
    previous = read(folder)
    for entry in previous["games"] if previous else []:
        exe = entry["config"]["game"]["exe"]
        if _unpack(exe, folder) not in [_unpack(e, folder) for e in saved_exes] and (
            not linked or not os.path.exists(_unpack(exe, folder))
        ):
            entries.append(entry)

    data = _document(folder, root, entries)
    path = library_path(folder)
    with open(path + ".tmp", "w", encoding="utf-8") as library_file:
        json.dump(data, library_file, indent=2, ensure_ascii=False)
    if os.path.exists(path):
        shutil.copyfile(path, path + ".bak")
    os.replace(path + ".tmp", path)
    settings.write_setting(LINK_SETTING, folder)
    return len(entries)


def autosave(folder: str | None = None) -> None:
    """Updates the library file. A file this installation never saved or restored is left
    alone, so a fresh system cannot overwrite it with a nearly empty library."""
    linked = settings.read_setting(LINK_SETTING)
    folder = os.path.realpath(folder or linked) if folder or linked else None
    if not folder or not os.path.isdir(folder) or not _local_games():
        return
    if folder != linked and os.path.exists(library_path(folder)):
        return
    try:
        save(folder)
    except (OSError, ValueError) as ex:
        logger.warning("Could not update the library file: %s", ex)


@dataclass
class RestoreResult:
    added: int = 0
    present: int = 0
    missing: list = field(default_factory=list)  # names whose executable was not found
    failed: list = field(default_factory=list)  # "name: reason"


def _restore_game(entry, config, media_dir) -> None:
    prefix = config["game"].get("prefix")
    if prefix:
        prepare_prefix(prefix)
    for name in entry.get("media", []):
        kind, filename = os.path.basename(name).split("-", 1)
        source = os.path.join(media_dir, os.path.basename(name))
        destination = os.path.join(MEDIA_TYPES[kind]().dest_path, filename)
        if os.path.isfile(source) and not os.path.exists(destination):
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            shutil.copyfile(source, destination)

    fields = {key: entry[key] for key in GAME_FIELDS if key in entry}
    game_id = add_game(
        directory=os.path.dirname(config["game"]["exe"]),
        configpath=write_game_config(entry["slug"], config),
        installed=1,
        **fields,
    )
    for name in entry.get("categories", []):
        category = categories_db.get_category_by_name(name)
        category_id = category["id"] if category else categories_db.add_category(name)
        categories_db.add_game_to_category(game_id, category_id)


def restore(folder: str) -> RestoreResult:
    """Adds every game of the saved library that is not in the library yet."""
    folder = os.path.realpath(folder)
    data = read(folder)
    if not data:
        raise FileNotFoundError(library_path(folder))
    result = _restore(data, folder, os.path.join(folder, MEDIA_DIR))
    settings.write_setting(LINK_SETTING, folder)
    return result


def import_zip(path: str, games_folder: str | None = None) -> RestoreResult:
    """Adds the games of an exported .zip. 'games_folder' is where they are now,
    if that differs from where they were at the time of the export."""
    data = read_zip(path)
    folder = os.path.realpath(games_folder or data["games_folder"])
    with tempfile.TemporaryDirectory() as media_dir, zipfile.ZipFile(path) as archive:
        for member in archive.namelist():
            name = os.path.basename(member)
            if name and member == "%s/%s" % (MEDIA_DIR, name):  # nothing is written outside media_dir
                with open(os.path.join(media_dir, name), "wb") as picture:
                    picture.write(archive.read(member))
        return _restore(data, folder, media_dir)


def _restore(data: dict, folder: str, media_dir: str) -> RestoreResult:
    existing = set()
    for game in _local_games():
        exe = _config_of(game).get("game", {}).get("exe")
        if exe:
            existing.add(os.path.realpath(exe))

    wine = LutrisConfig(runner_slug="wine")
    if data.get("wine") and not wine.raw_runner_config:
        wine.raw_runner_config.update(_unpack(data["wine"], folder))
        wine.save()

    if data.get("prefix_root") and not settings.read_setting(prefixes.ROOT_SETTING):
        prefixes.set_root(_unpack(data["prefix_root"], folder))

    result = RestoreResult()
    for entry in data["games"]:
        try:
            config = _unpack(entry["config"], folder)
            exe = config["game"]["exe"]
            if os.path.realpath(exe) in existing:
                result.present += 1
            elif not os.path.isfile(exe):
                result.missing.append(entry["name"])
            else:
                _restore_game(entry, config, media_dir)
                existing.add(os.path.realpath(exe))
                result.added += 1
        except Exception as ex:  # one broken entry must not stop the rest
            logger.exception("Could not restore %s", entry.get("name"))
            result.failed.append("%s: %s" % (entry.get("name"), ex))
    return result


def _device(path: str) -> str:
    path = os.path.realpath(path)
    best, device = "", ""
    with open("/proc/mounts", encoding="utf-8") as mounts:
        for line in mounts:
            source, mount_point = line.split()[:2]
            mount_point = mount_point.replace("\\040", " ")
            inside = path == mount_point or path.startswith(mount_point.rstrip("/") + "/")
            if inside and len(mount_point) >= len(best):
                best, device = mount_point, source
    return device


def on_system_drive(path: str) -> bool:
    """True if 'path' shares a partition with the system or home, so a reinstall may erase it."""
    return _device(path) in (_device("/"), _device(os.path.expanduser("~")))
