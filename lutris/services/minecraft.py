"""Minecraft source: instances found on this computer, played through Prism Launcher."""

import json
import os
import subprocess
from dataclasses import asdict
from gettext import gettext as _

from gi.repository import GdkPixbuf, Gio, Gtk

from lutris import settings
from lutris.config import write_game_config
from lutris.database.games import add_game, get_game_for_service
from lutris.gui.dialogs import ErrorDialog, NoticeDialog, QuestionDialog
from lutris.gui.widgets.progress_box import ProgressInfo
from lutris.services.base import SERVICE_GAMES_LOADED, SERVICE_LOGIN, BaseService, LutrisBanner, LutrisCoverart, LutrisIcon
from lutris.services.service_game import ServiceGame
from lutris.straycat import downloads, minecraft
from lutris.util import http, system
from lutris.util.log import logger
from lutris.util.strings import slugify


class MinecraftCover(LutrisCoverart):
    service = "minecraft"
    source = "local"


class MinecraftBanner(LutrisBanner):
    service = "minecraft"
    source = "local"


class MinecraftGame(ServiceGame):
    service = "minecraft"
    runner = "linux"


class MinecraftService(BaseService):
    id = "minecraft"
    name = _("Minecraft")
    description = _("Instances of CurseForge, Prism Launcher and MultiMC, played through Prism Launcher")
    icon = "view-grid-symbolic"
    local = True
    medias = {"coverart_big": MinecraftCover, "banner": MinecraftBanner}
    default_format = "coverart_big"

    def load(self):
        slugs = set()
        for instance in minecraft.find_instances():
            slug = base = "minecraft-%s" % (slugify(instance.name) or instance.appid)
            number = 2
            while slug in slugs:
                slug = "%s-%d" % (base, number)
                number += 1
            slugs.add(slug)

            game = MinecraftGame()
            game.appid = instance.appid
            game.name = instance.name if slug == base else "%s (%s)" % (instance.name, os.path.basename(instance.folder))
            game.slug = game.lutris_slug = slug
            game.details = json.dumps(asdict(instance))
            game.save()
            _save_pictures(slug, instance.picture)

            installed = get_game_for_service(self.id, instance.appid)
            if installed and installed["installed"]:  # follow updates of the mod pack
                try:
                    minecraft.prepare(instance)
                except OSError as ex:
                    logger.warning("Could not update %s in Prism Launcher: %s", instance.name, ex)

    def is_launchable(self):
        return True  # the button opens Prism Launcher, or offers to install it

    def get_run_button(self):
        if minecraft.find_prism():
            return "media-playback-start-symbolic", _("Open Prism Launcher")
        return "folder-download-symbolic", _("Install Prism Launcher")

    def run(self, launch_ui_delegate):
        prism = minecraft.find_prism()
        if not prism:
            self.offer_prism(parent=launch_ui_delegate)
            return
        subprocess.Popen(  # pylint: disable=consider-using-with
            [prism, "--dir", minecraft.prism_data_dir()], env=system.get_environment(), start_new_session=True
        )

    def offer_prism(self, parent=None, then=None):
        question = QuestionDialog(
            {
                "parent": parent,
                "title": _("Install Prism Launcher"),
                "question": _(
                    "Minecraft is played through Prism Launcher, which is not installed.\n\n"
                    "Download it now (about 100 MB) from its official releases?"
                ),
            }
        )
        if question.result != Gtk.ResponseType.YES:
            return

        self.download_prism(parent, then)

    def download_prism(self, parent=None, then=None):
        """Downloads Prism Launcher, showing the progress in the main window."""
        state = {"done": 0, "total": 0, "cancelled": False}

        def cancel():
            state["cancelled"] = True

        task = downloads.Task("Prism Launcher", cancel=cancel)

        def progress(done, total):
            if state["cancelled"]:
                raise InterruptedError("cancelled")
            state.update(done=done, total=total)
            task.update(downloads.describe_bytes(done, total), done / total if total else None)

        def progress_info():
            if not state["total"]:
                return ProgressInfo(None, _("Prism: starting…"), cancel)
            label = _("Prism: %d / %d MB") % (state["done"] // 10**6, state["total"] // 10**6)
            return ProgressInfo(state["done"] / state["total"], label, cancel)

        def installed(_path):
            task.finish(_("Installed"))
            SERVICE_LOGIN.fire(self)  # redraws the sidebar button
            if then:
                then()
            else:
                NoticeDialog(
                    _("Prism Launcher is installed. Sign in with your Microsoft account there once."), parent=parent
                )

        def failed(error):
            task.finish(_("Cancelled") if isinstance(error, InterruptedError) else _("Failed: %s") % error)
            if not isinstance(error, InterruptedError):
                ErrorDialog(_("Prism Launcher could not be installed: %s") % error, parent=parent)

        started = Gio.Application.get_default().window.download_queue.start(
            operation=lambda: minecraft.install_prism(progress),
            progress_function=progress_info,
            completion_function=installed,
            error_function=failed,
            operation_name="install_prism",  # a second click does not start another download
        )
        if started:
            downloads.add(task)

    def install(self, db_game, update=False):
        """Adds the instance to the library. Nothing is downloaded or copied."""
        prism = minecraft.find_prism()
        if not prism:
            self.offer_prism(then=lambda: self.install(db_game))
            return None
        instance = minecraft.Instance(**json.loads(db_game["details"]))
        instance_id = minecraft.prepare(instance)
        slug = db_game["slug"]
        config = {
            "game": {
                "exe": prism,
                "args": '--dir "%s" --launch "%s"' % (minecraft.prism_data_dir(), instance_id),
                "working_dir": instance.folder,
            },
            # The Steam container cannot start an AppImage, and Prism brings its own libraries
            "system": {"disable_runtime": True, "runtime": "host"},
        }
        fields = {}
        if instance.playtime:
            fields["playtime"] = instance.playtime
        if instance.lastplayed:
            fields["lastplayed"] = instance.lastplayed
        # No 'directory': removing the game must never offer to delete the instance
        game_id = add_game(
            name=db_game["name"],
            runner="linux",
            slug=slug,
            installed=1,
            installer_slug=slug,
            configpath=write_game_config(slug, config),
            service=self.id,
            service_id=db_game["appid"],
            **fields,
        )
        SERVICE_GAMES_LOADED.fire(self)
        return game_id

    def add_installed_games(self):
        """Nothing is added by itself: a game joins the library when it is first played."""

    def get_installed_runner_name(self, db_game):
        return "linux"

    def get_game_platforms(self, db_game):
        return ["Linux"]

    def get_game_directory(self, _installer):
        return ""


def _save_pictures(slug: str, picture: str) -> None:
    """Puts the instance's square picture on the cover shapes. Without one, Straycat's
    placeholder is shown."""
    if not picture:
        return
    medias = ((MinecraftCover(), ".jpg", "jpeg"), (MinecraftBanner(), ".jpg", "jpeg"), (LutrisIcon(), ".png", "png"))
    targets = []
    for media, extension, image_type in medias:
        name = "lutris_%s" % slug if extension == ".png" else slug
        path = os.path.join(media.dest_path, name + extension)
        if not os.path.exists(path):
            targets.append((path, media.custom_media_storage_size, image_type))
    if not targets:
        return
    source = picture
    downloaded = os.path.join(settings.CACHE_DIR, "%s.picture" % slug)
    try:
        if picture.startswith(("http://", "https://")):
            http.Request(picture).get().write_to_file(downloaded)
            source = downloaded
        image = GdkPixbuf.Pixbuf.new_from_file(source)
        for path, (width, height), image_type in targets:
            scale = min(width / image.get_width(), height / image.get_height())
            fit_w, fit_h = max(1, int(image.get_width() * scale)), max(1, int(image.get_height() * scale))
            canvas = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, width, height)
            canvas.fill(0x17110EFF)
            left, top = (width - fit_w) // 2, (height - fit_h) // 2
            image.composite(
                canvas, left, top, fit_w, fit_h, left, top, scale, scale, GdkPixbuf.InterpType.BILINEAR, 255
            )
            if image_type == "jpeg":  # no alpha channel in JPEG
                flat = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, width, height)
                canvas.composite(flat, 0, 0, width, height, 0, 0, 1, 1, GdkPixbuf.InterpType.NEAREST, 255)
                canvas = flat
            canvas.savev(path, image_type, [], [])
    except Exception as ex:  # a missing picture must not stop the reload
        logger.warning("No picture for %s from %s: %s", slug, picture, ex)
    finally:
        if os.path.exists(downloaded):
            os.remove(downloaded)
