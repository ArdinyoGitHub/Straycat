"""Console Mode: a fullscreen, controller-driven view of the library."""

import math
import os
import time
from gettext import gettext as _

from gi.repository import Gdk, GdkPixbuf, GLib, Graphene, Gsk, Gtk, Pango

from lutris import settings
from lutris.database import categories
from lutris.database.games import get_games
from lutris.game import GAME_STOPPED, Game
from lutris.gui.views.store_item import StoreItem
from lutris.services.base import LutrisBanner, LutrisCoverart, LutrisIcon
from lutris.services.service_media import resolve_media_path
from lutris.straycat import placeholder
from lutris.straycat.hero import steam_hero_path
from lutris.util.gamecontrollerdb import GameControllerDB
from lutris.util.joypad import get_sdl_identifier
from lutris.util.log import logger

try:
    import evdev
    from evdev import ecodes as e
except ImportError:
    evdev = None

ACCENT = (0.80, 0.53, 0.35)  # the orange of the Straycat icon
REPEAT_DELAY, REPEAT_RATE = 0.40, 0.11


def tab_names():
    return [_("All Games"), _("Favorites"), _("Recent")]


# What each button of the SDL mapping does, named after its place on an Xbox pad
SDL_ACTIONS = {
    "a": "accept", "b": "back", "x": "options", "y": "favorite",
    "leftshoulder": "prev_tab", "rightshoulder": "next_tab",
    "start": "menu", "back": "menu",
    "dpleft": "left", "dpright": "right", "dpup": "up", "dpdown": "down",
}


def button_actions(dev):
    """Map the key codes of a gamepad to actions.

    Key codes do not tell where a button is: plain HID pads just number them, so the
    SDL controller database is asked first."""
    try:
        mapping = GameControllerDB()[get_sdl_identifier(dev.info)]
    except (OSError, KeyError, ValueError):
        # Unknown pad: assume the Linux gamepad layout. Sony pads report the two
        # upper face buttons the other way round.
        sony = dev.info.vendor == 0x054C
        return {
            e.BTN_SOUTH: "accept", e.BTN_EAST: "back",
            0x133: "favorite" if sony else "options",
            0x134: "options" if sony else "favorite",
            e.BTN_TL: "prev_tab", e.BTN_TR: "next_tab",
            e.BTN_START: "menu", e.BTN_SELECT: "menu",
            e.BTN_DPAD_LEFT: "left", e.BTN_DPAD_RIGHT: "right",
            e.BTN_DPAD_UP: "up", e.BTN_DPAD_DOWN: "down",
        }
    # SDL numbers buttons from BTN_JOYSTICK up, then the codes below it
    codes = sorted(dev.capabilities().get(e.EV_KEY, []), key=lambda c: (c < e.BTN_JOYSTICK, c))
    actions = {}
    for name, source in mapping.keys.items():
        # "b3" is button 3; d-pads on hats ("h0.1") arrive as axes and need no entry
        if name in SDL_ACTIONS and source.startswith("b") and int(source[1:]) < len(codes):
            actions[codes[int(source[1:])]] = SDL_ACTIONS[name]
    return actions


class Gamepads:
    """Reads every connected gamepad without grabbing it, so games still get input."""

    def __init__(self, on_action):
        self.on_action = on_action
        self.devices = {}  # path -> (device, watch id, {key code: action})
        self.held = {}  # (path, axis) -> [action, next repeat time]
        self.ignored = {}  # path -> identity of a device that is not a gamepad
        self.timers = []
        if evdev:
            self.scan()
            self.timers = [GLib.timeout_add_seconds(2, self.scan), GLib.timeout_add(30, self.repeat)]

    def close(self):
        for timer in self.timers:
            GLib.source_remove(timer)
        for path in list(self.devices):
            GLib.source_remove(self.devices[path][1])
            self.drop(path)
        self.timers = []

    def scan(self):
        for path in evdev.list_devices():
            if path in self.devices:
                continue
            try:
                # Opening and closing input devices is slow enough to freeze the
                # interface, so a rejected one is only opened again if it changes.
                stat = os.stat(path)
                identity = (stat.st_ino, stat.st_ctime_ns)
                if self.ignored.get(path) == identity:
                    continue
                dev = evdev.InputDevice(path)
                if e.BTN_SOUTH not in dev.capabilities().get(e.EV_KEY, []):
                    dev.close()
                    self.ignored[path] = identity
                    continue
            except OSError:
                continue
            watch = GLib.io_add_watch(dev.fd, GLib.PRIORITY_DEFAULT,
                                      GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, self.read, path)
            self.devices[path] = (dev, watch, button_actions(dev))
        return True

    def drop(self, path):
        dev = self.devices.pop(path)[0]
        dev.close()
        self.held = {k: v for k, v in self.held.items() if k[0] != path}

    def read(self, _fd, condition, path):
        dev = self.devices[path][0]
        if condition & (GLib.IO_HUP | GLib.IO_ERR):
            self.drop(path)
            return False
        try:
            for event in dev.read():
                self.handle(path, dev, event)
        except BlockingIOError:
            pass
        except OSError:
            self.drop(path)
            return False
        return True

    def handle(self, path, dev, ev):
        if ev.type == e.EV_KEY:
            action = self.devices[path][2].get(ev.code)
            if not action:
                return
            if action in ("left", "right", "up", "down"):
                self.direction((path, ev.code), action if ev.value else None)
            elif ev.value == 1:
                self.on_action(action)
        elif ev.type == e.EV_ABS:
            names = {e.ABS_X: ("left", "right"), e.ABS_HAT0X: ("left", "right"),
                     e.ABS_Y: ("up", "down"), e.ABS_HAT0Y: ("up", "down")}
            if ev.code not in names:
                return
            info = dev.absinfo(ev.code)
            half = (info.max - info.min) / 2 or 1
            pos = (ev.value - (info.min + half)) / half
            low, high = names[ev.code]
            self.direction((path, ev.code), low if pos < -0.55 else high if pos > 0.55 else None)

    def direction(self, key, action):
        if action is None:
            self.held.pop(key, None)
        elif self.held.get(key, [None])[0] != action:
            self.held[key] = [action, time.monotonic() + REPEAT_DELAY]
            self.on_action(action)

    def repeat(self):
        now = time.monotonic()
        for state in list(self.held.values()):
            if now >= state[1]:
                state[1] = now + REPEAT_RATE
                self.on_action(state[0])
        return True


def rgba(r, g, b, a=1.0):
    color = Gdk.RGBA()
    color.red, color.green, color.blue, color.alpha = r, g, b, a
    return color


def rect(x, y, w, h):
    return Graphene.Rect().init(x, y, w, h)


def rounded(x, y, w, h, radius):
    # Keep hold of the struct: the one init_from_rect() returns does not own its memory
    shape = Gsk.RoundedRect()
    shape.init_from_rect(rect(x, y, w, h), radius)
    return shape


def point(x, y):
    return Graphene.Point().init(x, y)


def gradient(snapshot, area, start, end, *stops):
    """Fill 'area' with a gradient; each stop is (offset, (r, g, b, a))."""
    color_stops = []
    for offset, color in stops:
        stop = Gsk.ColorStop()
        stop.offset, stop.color = offset, rgba(*color)
        color_stops.append(stop)
    snapshot.append_linear_gradient(rect(*area), point(*start), point(*end), color_stops)


def fill_rounded(snapshot, x, y, w, h, radius, color):
    snapshot.push_rounded_clip(rounded(x, y, w, h, radius))
    snapshot.append_color(rgba(*color), rect(x, y, w, h))
    snapshot.pop()


class Canvas(Gtk.Widget):
    """Draws with GTK's scene graph, so scaling and blending happen on the GPU."""

    def __init__(self, render):
        super().__init__(hexpand=True, vexpand=True)
        self.render = render

    def do_snapshot(self, snapshot):
        self.render(snapshot, self.get_width(), self.get_height())


class ConsoleWindow(Gtk.ApplicationWindow):
    def __init__(self, application):
        super().__init__(application=application, title=_("Straycat Console Mode"))
        self.set_default_size(1280, 720)
        self.tab = 0
        self.index = 0
        self.scroll = 0.0
        self.menu = None  # selected row of the menu, or None
        self.session = None  # {"id", "name", "started", "seen", "confirm"} while a game runs
        self.toast = ("", 0.0)
        self.images = {}
        self.art_paths = {}  # (game id, kind) -> file, looked up again on reload
        self.hits = []  # (x, y, w, h, callback) for mouse input
        self.games, self.favorites = [], set()
        self.reload()

        self.gliding = None  # [tick callback id, time of the last frame]
        self.area = Canvas(self.render)
        click = Gtk.GestureClick(button=1)
        click.connect("pressed", self.on_click)
        self.area.add_controller(click)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
        wheel.connect("scroll", self.on_scroll)
        self.area.add_controller(wheel)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_key)
        self.add_controller(keys)
        self.set_child(self.area)
        self.connect("close-request", self.on_close)

        self.pads = Gamepads(self.on_pad)
        self.timers = [GLib.timeout_add_seconds(1, self.tick)]
        self.stopped_registration = GAME_STOPPED.register(self.on_game_stopped)

    def on_close(self, *_args):
        self.stopped_registration.unregister()
        for timer in self.timers:
            GLib.source_remove(timer)
        self.timers = []
        self.pads.close()
        return False

    # ----- data

    def reload(self):
        current = self.current()["id"] if getattr(self, "games", None) and self.current() else None
        if hasattr(self, "art_paths"):
            self.art_paths.clear()
        hidden = set(categories.get_game_ids_for_categories([".hidden"]))
        self.favorites = {str(i) for i in categories.get_game_ids_for_categories(["favorite"])}
        hidden = {str(i) for i in hidden}
        self.games = [g for g in get_games(filters={"installed": 1}) if str(g["id"]) not in hidden]
        self.games.sort(key=lambda g: (g["sortname"] or g["name"] or "").casefold())
        ids = [g["id"] for g in self.visible()]
        self.index = ids.index(current) if current in ids else min(self.index, max(len(ids) - 1, 0))

    def visible(self):
        if self.tab == 1:
            return [g for g in self.games if str(g["id"]) in self.favorites]
        if self.tab == 2:
            played = [g for g in self.games if g["lastplayed"]]
            return sorted(played, key=lambda g: -g["lastplayed"])[:20]
        return self.games

    def current(self):
        games = self.visible()
        return games[self.index] if 0 <= self.index < len(games) else None

    # ----- actions

    def notify_user(self, text):
        self.toast = (text, time.monotonic() + 6)
        self.area.queue_draw()

    def play(self):
        game = self.current()
        if not game:
            return
        application = self.get_application()
        game_id = str(game["id"])
        self.session = {"id": game_id, "name": game["name"], "started": time.monotonic(),
                        "seen": False, "confirm": False}
        if application.is_game_running_by_id(game_id):
            return
        launched = Game(game_id)
        launched.game_error.register(self.on_game_error)
        if not launched.launch(application.launch_ui_delegate):
            self.session = None

    def on_game_error(self, error):
        logger.error("Unable to launch game: %s", error)
        self.session = None
        self.notify_user(str(error))

    def on_game_stopped(self, game):
        if self.session and str(game.id) == self.session["id"]:
            self.session = None
            self.reload()
            self.glide()
            self.present()
            self.area.queue_draw()

    def toggle_favorite(self):
        game = self.current()
        if not game:
            return
        is_favorite = str(game["id"]) in self.favorites
        Game(str(game["id"])).mark_as_favorite(not is_favorite)
        self.notify_user(_("Removed from favorites") if is_favorite else _("Added to favorites"))
        self.reload()

    def menu_items(self):
        items = []
        game = self.current()
        if game:
            favorite = str(game["id"]) in self.favorites
            items.append((_("Play"), self.play))
            items.append((_("Remove from favorites") if favorite else _("Add to favorites"), self.toggle_favorite))
        items.append((_("Exit console mode"), self.close))
        return items

    def switch_tab(self, tab):
        self.tab = tab % len(tab_names())
        self.index, self.scroll = 0, 0.0

    def move(self, step):
        self.index = max(0, min(len(self.visible()) - 1, self.index + step))
        self.glide()

    def stop_game(self):
        if not self.session["confirm"]:
            self.session["confirm"] = True
            return
        for game in self.get_application().get_running_games():
            if str(game.id) == self.session["id"]:
                game.force_stop()
        self.notify_user(_("Closing %s") % self.session["name"])

    def act(self, action):
        if self.session:
            if action == "options" and self.session["seen"]:
                self.stop_game()
            elif action == "back":
                self.session = None
        elif self.menu is not None:
            items = self.menu_items()
            if action == "up":
                self.menu = (self.menu - 1) % len(items)
            elif action == "down":
                self.menu = (self.menu + 1) % len(items)
            elif action == "accept":
                callback = items[self.menu][1]
                self.menu = None
                callback()
            elif action in ("back", "menu", "options"):
                self.menu = None
        elif action == "left":
            self.move(-1)
        elif action == "right":
            self.move(1)
        elif action == "accept":
            self.play()
        elif action == "favorite":
            self.toggle_favorite()
        elif action in ("menu", "options", "back"):
            self.menu = 0
        elif action == "prev_tab":
            self.switch_tab(self.tab - 1)
        elif action == "next_tab":
            self.switch_tab(self.tab + 1)
        self.area.queue_draw()

    # ----- input

    def on_pad(self, action):
        # Never react while another window (normally the game) has focus.
        if self.is_active():
            self.act(action)

    def on_key(self, _controller, keyval, _keycode, _state):
        keys = {
            "Left": "left", "Right": "right", "Up": "up", "Down": "down",
            "Return": "accept", "KP_Enter": "accept", "space": "accept",
            "Escape": "back", "BackSpace": "back", "f": "favorite", "x": "options",
            "m": "menu", "Menu": "menu", "q": "prev_tab", "e": "next_tab",
            "Page_Up": "prev_tab", "Page_Down": "next_tab",
        }
        name = Gdk.keyval_name(keyval)
        if name in keys:
            self.act(keys[name])
        elif name == "F11":
            self.unfullscreen() if self.is_fullscreen() else self.fullscreen()
        else:
            return False
        return True

    def on_click(self, _gesture, _presses, event_x, event_y):
        for x, y, w, h, callback in reversed(self.hits):
            if x <= event_x <= x + w and y <= event_y <= y + h:
                callback()
                self.area.queue_draw()
                break

    def on_scroll(self, _controller, dx, dy):
        delta = dx or dy
        if delta:
            self.act("left" if delta < 0 else "right")
        return True

    # ----- timers

    def glide(self):
        """Animate the carousel towards the selection, one step per displayed frame."""
        if not self.gliding and self.scroll != self.index:
            self.gliding = [self.area.add_tick_callback(self.animate), None]

    def animate(self, _widget, clock):
        now = clock.get_frame_time() / 1e6
        elapsed = now - self.gliding[1] if self.gliding[1] else 1 / 60
        self.gliding[1] = now
        delta = self.index - self.scroll
        done = abs(delta) <= 0.002
        # Time based, so the speed is the same at any frame rate
        self.scroll = float(self.index) if done else self.scroll + delta * (1 - math.exp(-elapsed / 0.065))
        self.area.queue_draw()
        if done:
            self.gliding = None
        return not done

    def tick(self):
        if self.session:
            if self.get_application().is_game_running_by_id(self.session["id"]):
                self.session["seen"] = True
            elif self.session["seen"]:
                self.session = None
                self.reload()
            elif time.monotonic() - self.session["started"] > 90:
                self.session = None
                self.notify_user(_("The game did not start. Check its log in Straycat."))
        elif int(time.time()) % 10 == 0:
            self.reload()
            self.glide()
        self.area.queue_draw()
        return True

    # ----- drawing

    def image(self, game, kind):
        """The cover, banner or icon of a game, found the way the main window finds it,
        or Steam's hero image."""
        wanted = (game["id"], kind)
        if wanted not in self.art_paths:
            if kind == "hero":
                path = steam_hero_path(game)
            else:
                media = {"cover": LutrisCoverart, "banner": LutrisBanner, "icon": LutrisIcon}[kind]()
                found = resolve_media_path(StoreItem(game, None, media).get_media_paths())
                path = found.path if found.exists else None
            # The modification time makes a replaced file load again.
            self.art_paths[wanted] = (path, os.path.getmtime(path)) if path else None
        key = self.art_paths[wanted]
        if not key:
            return None
        if key not in self.images:
            try:
                limit = 1920 if kind == "hero" else 900
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(key[0], limit, limit)
                self.images[key] = Gdk.Texture.new_for_pixbuf(pixbuf)
            except GLib.Error:
                self.images[key] = None
        return self.images[key]

    def placeholder(self, name):
        path = placeholder.path(name, (600, 900))
        if path not in self.images:
            self.images[path] = Gdk.Texture.new_for_pixbuf(GdkPixbuf.Pixbuf.new_from_file(path))
        return self.images[path]

    @staticmethod
    def paint_cover(snapshot, texture, x, y, w, h, alpha=1.0):
        scale = max(w / texture.get_width(), h / texture.get_height())
        width, height = texture.get_width() * scale, texture.get_height() * scale
        snapshot.push_clip(rect(x, y, w, h))
        snapshot.push_opacity(alpha)
        snapshot.append_scaled_texture(texture, Gsk.ScalingFilter.TRILINEAR,
                                       rect(x + (w - width) / 2, y + (h - height) / 2, width, height))
        snapshot.pop()
        snapshot.pop()

    def text(self, snapshot, string, x, y, size, color=(1, 1, 1), alpha=1.0, bold=False,
             width=None, align="left", lines=1):
        """Draw text with its top at y; x is the left, centre or right edge. Returns its width."""
        layout = self.area.create_pango_layout(None)
        font = Pango.FontDescription("Sans Bold" if bold else "Sans")
        font.set_absolute_size(max(size, 1) * Pango.SCALE)
        layout.set_font_description(font)
        layout.set_text(string or "", -1)
        if width:
            layout.set_width(int(width * Pango.SCALE))
            layout.set_height(-lines)
            layout.set_ellipsize(Pango.EllipsizeMode.END)
            layout.set_wrap(Pango.WrapMode.WORD_CHAR)
            layout.set_alignment({"left": Pango.Alignment.LEFT, "center": Pango.Alignment.CENTER,
                                  "right": Pango.Alignment.RIGHT}[align])
        tw = layout.get_pixel_size()[0]
        box = width or tw
        snapshot.save()
        snapshot.translate(point(x - {"left": 0, "center": box / 2, "right": box}[align], y))
        snapshot.append_layout(layout, rgba(*color, alpha))
        snapshot.restore()
        return tw

    def tile(self, snapshot, game, x, y, w, h, u, alpha):
        snapshot.push_rounded_clip(rounded(x, y, w, h, 18 * u))
        cover = self.image(game, "cover") or self.image(game, "banner")
        if cover:
            self.paint_cover(snapshot, cover, x, y, w, h, alpha)
        else:
            self.paint_cover(snapshot, self.placeholder(game["name"]), x, y, w, h, alpha)
            self.text(snapshot, game["name"], x + w / 2, y + h * 0.72, w * 0.10, alpha=alpha, bold=True,
                      width=w * 0.86, align="center", lines=3)
        snapshot.pop()

    def render(self, snapshot, W, H):
        u = min(H / 1080, W / 1600)  # design units: 1080p, shrunk on narrow screens
        margin = 96 * u
        self.hits = []
        game = self.current()

        gradient(snapshot, (0, 0, W, H), (0, 0), (W, H), (0, (0.035, 0.035, 0.04, 1)), (1, (0, 0, 0, 1)))
        if game:
            hero = self.image(game, "hero")
            art = hero or self.image(game, "banner") or self.image(game, "cover")
            if art:
                # The hero is sharp enough to show more of; the others are upscaled
                self.paint_cover(snapshot, art, 0, 0, W, H, 0.50 if hero else 0.30)
        gradient(snapshot, (0, 0, W, H), (0, H * 0.35), (0, H), (0, (0, 0, 0, 0)), (1, (0, 0, 0, 0.85)))

        # top bar: tabs and clock
        x = margin
        for i, name in enumerate(tab_names()):
            width = self.text(snapshot, name, x, 56 * u, 32 * u, alpha=1 if i == self.tab else 0.45,
                              bold=i == self.tab)
            if i == self.tab:
                snapshot.append_color(rgba(*ACCENT), rect(x, 108 * u, width, 5 * u))
            self.hits.append((x, 40 * u, width, 80 * u, lambda i=i: self.switch_tab(i)))
            x += width + 56 * u
        self.text(snapshot, time.strftime("%H:%M"), W - margin, 52 * u, 40 * u, align="right")

        # carousel
        games = self.visible()
        tile_w, tile_h, gap = 300 * u, 450 * u, 36 * u
        big = 1.14
        centre_y = 420 * u + (H - 1080 * u) / 2
        anchor = margin + tile_w * big / 2
        for i, item in enumerate(games):
            off = i - self.scroll
            focus = max(0.0, 1 - abs(off))
            scale = 1 + (big - 1) * focus
            cx = anchor + off * (tile_w + gap) + max(-1, min(1, off)) * tile_w * (big - 1) / 2
            w, h = tile_w * scale, tile_h * scale
            if cx + w / 2 < 0 or cx - w / 2 > W:
                continue
            tx, ty = cx - w / 2, centre_y - h / 2
            self.tile(snapshot, item, tx, ty, w, h, u, 0.35 if off < -0.5 else 1.0)
            if i == self.index:
                # 5 units wide, centred 7 units outside the tile
                outline = rounded(tx - 9.5 * u, ty - 9.5 * u, w + 19 * u, h + 19 * u, 25.5 * u)
                snapshot.append_border(outline, [5 * u] * 4, [rgba(*ACCENT)] * 4)
            self.hits.append((tx, ty, w, h, lambda i=i: self.click_tile(i)))

        if game:
            y = centre_y + tile_h * big / 2 + 40 * u
            icon = self.image(game, "icon")
            size, gap_icon = 56 * u, 20 * u
            room = W - 2 * margin - (size + gap_icon if icon else 0)
            name_width = self.text(snapshot, game["name"], margin, y, 56 * u, bold=True, width=room)
            if icon:
                self.paint_cover(snapshot, icon, margin + name_width + gap_icon, y + 5 * u, size, size)
            details = [(game["runner"] or "").title()]
            if str(game["year"] or "").strip():
                details.append(str(game["year"]))
            hours = game["playtime"] or 0
            details.append(_("%.1f hours played") % hours if hours else _("Not played yet"))
            if str(game["id"]) in self.favorites:
                details.append("★ " + _("Favorite"))
            self.text(snapshot, "   •   ".join(details), margin, y + 80 * u, 28 * u, alpha=0.7)
        else:
            empty = [_("No installed games. Add one in Straycat."),
                     _("No favorites yet. Select a game and press Y (F on keyboard)."),
                     _("Nothing played yet.")][self.tab]
            self.text(snapshot, empty, W / 2, H / 2, 34 * u, alpha=0.7, width=W - 2 * margin, align="center")

        self.hints(snapshot, W, H, u, [("A", _("Play"), "accept"), ("Y", _("Favorite"), "favorite"),
                                 ("LB RB", _("Tabs"), "next_tab"), ("☰", _("Menu"), "menu")])

        if self.menu is not None:
            self.draw_menu(snapshot, W, H, u)
        if self.session:
            self.draw_session(snapshot, W, H, u)
        if time.monotonic() < self.toast[1]:
            self.text(snapshot, self.toast[0], W / 2, 150 * u, 28 * u, width=W * 0.8, align="center")

    def hints(self, snapshot, W, H, u, hints):
        x, y = W - 96 * u, H - 76 * u
        for button, label, action in reversed(hints):
            right = x
            x -= self.text(snapshot, label, x, y + 4 * u, 26 * u, alpha=0.8, align="right") + 14 * u
            width = max(44 * u, len(button) * 19 * u)
            x -= width
            fill_rounded(snapshot, x, y, width, 44 * u, 22 * u, (1, 1, 1, 0.18))
            self.text(snapshot, button, x + width / 2, y + 8 * u, 22 * u, bold=True, width=width, align="center")
            self.hits.append((x, y, right - x, 44 * u, lambda a=action: self.act(a)))
            x -= 44 * u

    def dim(self, snapshot, W, H, alpha):
        snapshot.append_color(rgba(0, 0, 0, alpha), rect(0, 0, W, H))
        self.hits = []

    def draw_menu(self, snapshot, W, H, u):
        self.dim(snapshot, W, H, 0.7)
        items = self.menu_items()
        width, row = 620 * u, 88 * u
        x, y = (W - width) / 2, (H - row * len(items)) / 2
        for i, (label, _callback) in enumerate(items):
            top = y + i * row
            color = (*ACCENT, 0.9) if i == self.menu else (1, 1, 1, 0.08)
            fill_rounded(snapshot, x, top, width, row - 12 * u, 16 * u, color)
            self.text(snapshot, label, W / 2, top + 20 * u, 30 * u, bold=i == self.menu, width=width, align="center")
            self.hits.append((x, top, width, row, lambda i=i: self.click_menu(i)))

    def draw_session(self, snapshot, W, H, u):
        self.dim(snapshot, W, H, 0.98)
        seen = self.session["seen"]
        self.text(snapshot, _("Now playing") if seen else self.launch_status(), W / 2, H * 0.36, 32 * u, alpha=0.6,
                  width=W * 0.8, align="center")
        self.text(snapshot, self.session["name"], W / 2, H * 0.43, 64 * u, bold=True, width=W * 0.8, align="center")
        if self.session["confirm"]:
            self.text(snapshot, _("Press X again to force close. Unsaved progress will be lost."),
                      W / 2, H * 0.58, 30 * u, color=(1.0, 0.6, 0.4), width=W * 0.8, align="center")
        hints = [("B", _("Back to library"), "back")]
        if seen:
            hints.insert(0, ("X", _("Close game"), "options"))
        self.hints(snapshot, W, H, u, hints)

    def launch_status(self):
        for game in self.get_application().get_running_games():
            if str(game.id) == self.session["id"] and game.launch_status:
                return game.launch_status
        return _("Starting…")

    def click_tile(self, i):
        if i == self.index:
            self.play()
        else:
            self.index = i
            self.glide()

    def click_menu(self, i):
        self.menu = i
        self.act("accept")
