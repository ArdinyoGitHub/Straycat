"""Steam's wide library art, read from the local Steam client's cache."""

import glob
import os

from lutris.util.steam.config import search_in_steam_dirs


def steam_hero_path(game):
    """The hero image (about 1920x620) of a Steam game, or None if Steam has not cached one."""
    appid = str(game["service_id"] or "")
    if game["service"] != "steam" or not appid.isdigit():
        return None
    cache = search_in_steam_dirs("appcache/librarycache")
    if not cache:
        return None
    # Steam has used three layouts: <id>/, <id>/<hash>/ and <id>_ prefixed files
    for pattern in (appid + "/library_hero.jpg", appid + "/*/library_hero.jpg", appid + "_library_hero.jpg"):
        found = glob.glob(os.path.join(glob.escape(cache), pattern))
        if found:
            return max(found, key=os.path.getmtime)
    return None
