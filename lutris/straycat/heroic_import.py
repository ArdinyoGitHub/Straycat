"""Copies the games of a Heroic installation into Straycat.

Heroic is only read. Game files and Wine prefixes stay where they are. Sideloaded
games and installed GOG, Epic and Amazon games are brought over; store games are
added as plain Wine or Linux games, without the store's online services.
"""

import json
import os
from datetime import datetime

from lutris import settings
from lutris.config import write_game_config
from lutris.database import categories as categories_db
from lutris.database.games import add_game, get_games
from lutris.services.lutris import LutrisBanner, LutrisCoverart, download_lutris_media
from lutris.straycat import scanner
from lutris.straycat.lutris_import import ImportResult, _key
from lutris.util import http
from lutris.util.log import logger
from lutris.util.strings import slugify
from lutris.util.yaml import read_yaml_from_file


def _json(*parts) -> dict:
    try:
        with open(os.path.join(*parts), encoding="utf-8") as json_file:
            return json.load(json_file)
    except FileNotFoundError:
        return {}


class Installation:
    def __init__(self, folder: str):
        self.folder = folder

    def json(self, *parts) -> dict:
        return _json(self.folder, *parts)

    def games(self) -> list:
        """Installed games as dicts: id, title, store, platform, exe, directory, art."""
        return self._sideloaded() + self._gog() + self._epic() + self._amazon()

    def _sideloaded(self) -> list:
        result = []
        for game in self.json("sideload_apps", "library.json").get("games", []):
            install = game.get("install") or {}
            if game.get("is_installed") and install.get("executable"):  # browser games have none
                exe = install["executable"]
                result.append(
                    _entry(game["app_name"], game["title"], "sideload", install.get("platform"), exe, None, game)
                )
        return result

    def _art(self, cache: str) -> dict:
        data = self.json("store_cache", cache)
        return {g["app_name"]: g for g in data.get("library", data.get("games", [])) if "app_name" in g}

    def _gog(self) -> list:
        art = self._art("gog_library.json")
        result = []
        for game in self.json("gog_store", "installed.json").get("installed", []):
            app, folder = game.get("appName"), game.get("install_path")
            if not app or not folder or game.get("is_dlc"):
                continue
            info = art.get(app, {})
            title = info.get("title") or os.path.basename(folder)
            exe = os.path.join(folder, "start.sh") if game.get("platform") == "linux" else _gog_exe(folder, app)
            result.append(_entry(app, title, "gog", game.get("platform"), exe, folder, info))
        return result

    def _epic(self) -> list:
        art = self._art("legendary_library.json")
        result = []
        for app, game in self.json("legendaryConfig", "legendary", "installed.json").items():
            folder = game.get("install_path")
            if not folder or game.get("is_dlc"):
                continue
            exe = os.path.join(folder, game.get("executable", "").replace("\\", "/").lstrip("/"))
            entry = _entry(app, game.get("title") or app, "epic", game.get("platform"), exe, folder, art.get(app, {}))
            entry["args"] = game.get("launch_parameters") or ""
            result.append(entry)
        return result

    def _amazon(self) -> list:
        art = self._art("nile_library.json")
        library = self.json("nile_config", "nile", "library.json") or []
        titles = {g["product"]["id"]: g["product"].get("title") for g in library}
        result = []
        for game in self.json("nile_config", "nile", "installed.json") or []:
            app, folder = game.get("id"), game.get("path")
            if not app or not folder:
                continue
            title = titles.get(app) or os.path.basename(folder)
            fuel = _json(folder, "fuel.json").get("Main", {})
            command = fuel.get("Command", "").replace("\\", "/")
            exe = os.path.join(folder, command) if command else _scanned_exe(folder)
            result.append(_entry(app, title, "amazon", "Windows", exe, folder, art.get(app, {})))
        return result


def _entry(app, title, store, platform, exe, directory, art) -> dict:
    return {
        "id": app,
        "title": title,
        "store": store,
        "runner": "linux" if str(platform).lower() == "linux" else "wine",
        "exe": exe,
        "directory": directory or os.path.dirname(exe),
        "cover": art.get("art_square"),
        "banner": art.get("art_cover"),
        "args": "",
    }


def _scanned_exe(folder: str) -> str:
    for _kind, _title, exe, _others in scanner.scan_folder(folder):
        if exe:
            return exe
    return ""


def _gog_exe(folder: str, app: str) -> str:
    tasks = _json(folder, "goggame-%s.info" % app).get("playTasks", [])
    task = next((t for t in tasks if t.get("isPrimary")), tasks[0] if tasks else {})
    path = task.get("path", "").replace("\\", "/")
    return os.path.join(folder, path) if path else _scanned_exe(folder)


def find_installations() -> list:
    """Native and Flatpak Heroic."""
    home = os.path.expanduser("~")
    places = (".config/heroic", ".var/app/com.heroicgameslauncher.hgl/config/heroic")
    found = [Installation(os.path.join(home, place)) for place in places]
    return [i for i in found if os.path.isdir(i.folder)]


def _real_prefix(prefix: str) -> str:
    """Heroic's older Proton setups keep the Windows drive in a 'pfx' folder inside."""
    inner = os.path.join(prefix, "pfx")
    if not os.path.islink(inner) and os.path.isdir(os.path.join(inner, "drive_c")):
        return inner
    return prefix


def _config(game: dict, options: dict) -> dict:
    """Translates a Heroic game's settings into a Lutris game config."""
    exe = options.get("targetExe") or game["exe"]
    args = " ".join(a for a in (game["args"], options.get("launcherArgs")) if a)
    section = {"exe": exe}
    if args:
        section["args"] = args
    system: dict = {}
    env = {e["key"]: e["value"] for e in options.get("enviromentOptions") or [] if e.get("key")}
    if env:
        system["env"] = env
    wrappers = [" ".join(filter(None, (w.get("exe"), w.get("args")))) for w in options.get("wrapperOptions") or []]
    if wrappers:
        system["prefix_command"] = " ".join(wrappers)
    if options.get("showMangohud"):
        system["mangohud"] = True
    if options.get("useGameMode"):
        system["gamemode"] = True

    config = {"game": section, "system": system}
    if game["runner"] == "wine":
        if options.get("winePrefix"):
            section["prefix"] = _real_prefix(options["winePrefix"])
        wine = {}
        for heroic, lutris in (("enableEsync", "esync"), ("enableFsync", "fsync"), ("autoInstallDxvk", "dxvk")):
            if options.get(heroic) is False:
                wine[lutris] = False
        config["wine"] = wine
    return config


def _set_media(game: dict, slug: str) -> None:
    missing = False
    for url, media_type in ((game["cover"], LutrisCoverart), (game["banner"], LutrisBanner)):
        destination = media_type().get_possible_media_paths(slug)[0].path
        if os.path.exists(destination):
            continue
        if not url or not url.startswith(("http://", "https://", "file://")):
            missing = True
            continue
        try:
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            http.Request(url).get().write_to_file(destination)
        except (http.HTTPError, OSError) as ex:
            logger.warning("No picture for %s from %s: %s", slug, url, ex)
            missing = True
    if missing:
        try:
            download_lutris_media(slug)
        except Exception as ex:  # a missing picture must not stop the import
            logger.warning("No picture for %s: %s", slug, ex)


def import_from(installation: Installation) -> ImportResult:
    existing = set()
    for game in get_games():
        if game["configpath"]:
            path = os.path.join(settings.CONFIG_DIR, "games/%s.yml" % game["configpath"])
            existing.add(_key(game, read_yaml_from_file(path) or {}))

    store = installation.json("store", "config.json").get("games", {})
    times = installation.json("store", "timestamp.json")
    defaults = installation.json("config.json").get("defaultSettings", {})
    favourites = {g["appName"] for g in store.get("favourites", [])}
    hidden = {g["appName"] for g in store.get("hidden", [])}

    result = ImportResult()
    for game in installation.games():
        try:
            app = game["id"]
            options = installation.json("GamesConfig", "%s.json" % app).get(app) or defaults
            config = _config(game, options)
            if not config["game"]["exe"]:
                raise FileNotFoundError("no executable found in %s" % game["directory"])
            slug = slugify(game["title"])
            key = _key({"runner": game["runner"], "slug": slug}, config)
            if key in existing:
                result.present += 1
                continue

            fields = {}
            played = times.get(app, {})
            if played.get("totalPlayed"):
                fields["playtime"] = played["totalPlayed"] / 60  # Heroic counts minutes
            if played.get("lastPlayed"):
                last = datetime.fromisoformat(played["lastPlayed"].replace("Z", "+00:00"))
                fields["lastplayed"] = int(last.timestamp())
            game_id = add_game(
                name=game["title"],
                slug=slug,
                runner=game["runner"],
                directory=game["directory"],
                configpath=write_game_config(slug, config),
                installed=1,
                **fields,
            )
            existing.add(key)
            result.added += 1

            names = [
                name
                for name, apps in store.get("customCategories", {}).items()
                if any(a == app or a.startswith(app + "_") for a in apps)
            ]
            names += ["favorite"] if app in favourites else []
            names += [".hidden"] if app in hidden else []
            for name in names:
                category = categories_db.get_category_by_name(name)
                category_id = category["id"] if category else categories_db.add_category(name)
                categories_db.add_game_to_category(game_id, category_id)
            _set_media(game, slug)

            if not os.path.isfile(config["game"]["exe"]):
                result.missing.append(game["title"])
        except Exception as ex:  # one broken entry must not stop the rest
            logger.exception("Could not import %s", game.get("title"))
            result.failed.append("%s: %s" % (game.get("title"), ex))
    return result
