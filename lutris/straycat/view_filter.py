"""What the library filter menu hides."""

from lutris import settings
from lutris.database import categories as categories_db

OTHER = ""
HIDDEN_PLATFORMS = "straycat_hidden_platforms"
SHOW_HIDDEN = "straycat_show_hidden"
FAVORITES_ONLY = "straycat_favorites_only"
SEPARATOR = "|"


def platform_of(game: dict) -> str:
    return game.get("platform") or OTHER


def hidden_platforms() -> set[str]:
    value = settings.read_setting(HIDDEN_PLATFORMS)
    # The leading separator lets "Other" (an empty name) be stored by itself
    return set(value[1:].split(SEPARATOR)) if value else set()


def show_platform(platform: str, visible: bool) -> None:
    hidden = hidden_platforms()
    hidden.discard(platform) if visible else hidden.add(platform)
    value = SEPARATOR + SEPARATOR.join(sorted(hidden)) if hidden else ""
    settings.write_setting(HIDDEN_PLATFORMS, value)


def show_hidden() -> bool:
    return settings.read_bool_setting(SHOW_HIDDEN, False)


def favorites_only() -> bool:
    return settings.read_bool_setting(FAVORITES_ONLY, False)


def is_active() -> bool:
    return bool(hidden_platforms() or show_hidden() or favorites_only())


def reset() -> None:
    for key in (HIDDEN_PLATFORMS, SHOW_HIDDEN, FAVORITES_ONLY):
        settings.write_setting(key, "")


def apply(games: list, service=None) -> list:
    """Drops the games of unchecked platforms, and non-favourites if only favourites are wanted."""
    hidden = hidden_platforms()
    if hidden:
        games = [g for g in games if platform_of(g) not in hidden]
    if favorites_only():
        ids = set(categories_db.get_game_ids_for_categories(["favorite"]))
        if service:
            from lutris.database.games import get_games_by_ids  # noqa: PLC0415

            favorites = get_games_by_ids(ids)
            key = "slug" if service.id == "lutris" else "service_id"
            appids = {str(g[key]) for g in favorites if g.get(key)}
            games = [g for g in games if str(g.get("appid")) in appids]
        else:
            games = [g for g in games if str(g["id"]) in ids]
    return games
