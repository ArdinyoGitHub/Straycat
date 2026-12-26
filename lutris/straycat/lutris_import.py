"""Copies the games of a Lutris installation into Straycat.

Lutris is only read. Game files and Wine prefixes stay where they are, so saves
carry over and Lutris keeps working.
"""

import os
import shutil
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from lutris import settings
from lutris.config import write_game_config
from lutris.database import categories as categories_db
from lutris.database import sql
from lutris.database.games import add_game, get_games
from lutris.straycat.portable import MEDIA_TYPES
from lutris.util.log import logger
from lutris.util.yaml import read_yaml_from_file

FIELDS = (
    "name",
    "sortname",
    "slug",
    "installer_slug",
    "parent_slug",
    "platform",
    "runner",
    "executable",
    "directory",
    "lastplayed",
    "installed_at",
    "year",
    "playtime",
    "service",
    "service_id",
    "has_custom_banner",
    "has_custom_icon",
    "has_custom_coverart_big",
    "notes",
)
MAIN_FILE_KEYS = ("exe", "main_file", "appid", "gameid", "iso", "rom", "disk")


@dataclass
class Installation:
    data: str
    config: str

    def game_config(self, configpath: str) -> dict:
        for base in (self.data, self.config):
            path = os.path.join(base, "games", "%s.yml" % configpath)
            if os.path.isfile(path):
                return read_yaml_from_file(path) or {}
        return {}

    def rows(self, query: str) -> list:
        uri = Path(self.data, "pga.db").as_uri() + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True)
        try:
            connection.row_factory = sqlite3.Row
            return [dict(row) for row in connection.execute(query)]
        finally:
            connection.close()

    def games(self) -> list:
        return [g for g in self.rows("SELECT * FROM games") if g.get("installed") and g.get("configpath")]


def find_installations() -> list:
    """Native and Flatpak Lutris. Home paths are used directly, because XDG variables
    point at Straycat's own folders when it runs from the source tree."""
    home = os.path.expanduser("~")
    places = [(".local/share", ".config"), (".var/app/net.lutris.Lutris/data", ".var/app/net.lutris.Lutris/config")]
    found = []
    for data, config in places:
        installation = Installation(os.path.join(home, data, "lutris"), os.path.join(home, config, "lutris"))
        if os.path.isfile(os.path.join(installation.data, "pga.db")):
            found.append(installation)
    return found


def _key(game, config) -> tuple:
    section = config.get("game") or {}
    for name in MAIN_FILE_KEYS:
        if section.get(name):
            return game["runner"], str(section[name])
    return game["runner"], game["slug"]


@dataclass
class ImportResult:
    added: int = 0
    present: int = 0
    missing: list = field(default_factory=list)  # added, but the executable is not there
    failed: list = field(default_factory=list)  # "name: reason"


def _copy_if_new(source: str, destination: str) -> None:
    if os.path.isfile(source) and not os.path.exists(destination):
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        shutil.copyfile(source, destination)


def _copy_media(installation, slug: str) -> None:
    for kind, media_type in MEDIA_TYPES.items():
        media = media_type()
        if kind == "icon":  # icons live in the desktop's icon theme
            source_dir = os.path.join(os.path.dirname(installation.data), "icons/hicolor/128x128/apps")
        else:
            source_dir = os.path.join(installation.data, os.path.basename(media.dest_path))
        for path in media.get_possible_media_paths(slug):
            _copy_if_new(os.path.join(source_dir, os.path.basename(path.path)), path.path)


def _copy_runner_settings(installation) -> None:
    for base in (installation.data, installation.config):
        folder = os.path.join(base, "runners")
        if not os.path.isdir(folder):
            continue
        for entry in os.scandir(folder):
            if entry.is_file() and entry.name.endswith(".yml"):
                _copy_if_new(entry.path, os.path.join(settings.RUNNERS_CONFIG_DIR, entry.name))


def _categories_of(installation) -> dict:
    query = (
        "SELECT games_categories.game_id, categories.name FROM games_categories "
        "JOIN categories ON categories.id = games_categories.category_id"
    )
    result: dict = {}
    try:
        for row in installation.rows(query):
            result.setdefault(row["game_id"], []).append(row["name"])
    except sqlite3.OperationalError:  # very old Lutris without categories
        pass
    return result


def import_from(installation: Installation) -> ImportResult:
    existing = set()
    for game in get_games():
        if game["configpath"]:
            path = os.path.join(settings.CONFIG_DIR, "games/%s.yml" % game["configpath"])
            existing.add(_key(game, read_yaml_from_file(path) or {}))

    result = ImportResult()
    categories = _categories_of(installation)
    _copy_runner_settings(installation)
    for game in installation.games():
        try:
            config = installation.game_config(game["configpath"])
            if not config:
                raise FileNotFoundError("settings file of the game is missing")
            key = _key(game, config)
            if key in existing:
                result.present += 1
                continue
            _copy_media(installation, game["slug"])
            fields = {name: game[name] for name in FIELDS if game.get(name) not in (None, "")}
            game_id = add_game(configpath=write_game_config(game["slug"], config), installed=1, **fields)
            # add_game stamps the current time over the original install date
            if game.get("installed_at"):
                _restore_install_date(game_id, game["installed_at"])
            for name in categories.get(game["id"], []):
                category = categories_db.get_category_by_name(name)
                category_id = category["id"] if category else categories_db.add_category(name)
                categories_db.add_game_to_category(game_id, category_id)
            existing.add(key)
            result.added += 1

            exe = (config.get("game") or {}).get("exe")
            if exe and not os.path.isfile(os.path.join(game.get("directory") or "", os.path.expanduser(exe))):
                result.missing.append(game["name"])
        except Exception as ex:  # one broken entry must not stop the rest
            logger.exception("Could not import %s", game.get("name"))
            result.failed.append("%s: %s" % (game.get("name"), ex))
    return result


def _restore_install_date(game_id: str, installed_at: int) -> None:
    sql.db_update(settings.DB_PATH, "games", {"installed_at": installed_at}, {"id": game_id})
