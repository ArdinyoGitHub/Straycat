"""The Wine versions window: install and remove Wine and Proton builds."""

from gettext import gettext as _

from gi.repository import GLib, Gtk

from lutris.gui.dialogs import QuestionDialog
from lutris.gui.widgets.utils import open_uri
from lutris.straycat import downloads, wine_catalog
from lutris.util import system
from lutris.util.jobs import AsyncCall
from lutris.util.log import logger
from lutris.util.wine.wine import clear_wine_version_cache

# Kept here so that closing the window does not lose track of a running installation
_installations: dict = {}


class WineVersionsWindow(Gtk.Window):
    def __init__(self, parent=None, **kwargs):
        super().__init__(title=_("Wine versions"), default_width=680, default_height=520, **kwargs)
        if parent:
            self.set_transient_for(parent)
        self.rows: list = []  # functions that bring a row up to date

        stack = Gtk.Stack()
        switcher = Gtk.StackSwitcher(stack=stack, halign=Gtk.Align.CENTER, margin_top=8, margin_bottom=8)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(switcher)
        box.append(stack)
        self.set_child(box)

        for family in wine_catalog.FAMILIES[:2]:
            self._add_family(stack, family)
        self._add_steam_page(stack)
        for family in wine_catalog.FAMILIES[2:]:
            self._add_family(stack, family)

        self._timer = GLib.timeout_add(500, self._refresh)
        self.connect("close-request", self._on_close)

    def _on_close(self, _window):
        GLib.source_remove(self._timer)
        return False

    def _add_page(self, stack, key, title):
        listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, valign=Gtk.Align.START)
        scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True, child=listbox)
        stack.add_titled(scrolled, key, title)
        return listbox

    def _add_row(self, listbox, name, detail):
        row = Gtk.Box(spacing=12, margin_top=8, margin_bottom=8, margin_start=12, margin_end=12)
        labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        labels.append(Gtk.Label(label=name, xalign=0, wrap=True))
        status = Gtk.Label(label=detail, xalign=0, wrap=True)
        status.add_css_class("dim-label")
        labels.append(status)
        button = Gtk.Button(width_request=150, valign=Gtk.Align.CENTER)
        row.append(labels)
        row.append(button)
        listbox.append(Gtk.ListBoxRow(child=row, activatable=False))
        return status, button

    def _add_message(self, listbox, text):
        label = Gtk.Label(label=text, wrap=True, margin_top=18, margin_bottom=18)
        row = Gtk.ListBoxRow(child=label, activatable=False)
        listbox.append(row)
        return row

    def _add_family(self, stack, family):
        listbox = self._add_page(stack, family.key, family.title)
        waiting = self._add_message(listbox, _("Getting the list from GitHub…"))

        def on_fetched(builds, error):
            listbox.remove(waiting)
            if error:
                logger.error("Unable to list %s: %s", family.title, error)
                self._add_message(listbox, _("Could not get the list: %s") % error)
            builds = builds or []
            for build in builds + wine_catalog.installed_only(family, builds):
                self._add_build(listbox, build)

        AsyncCall(wine_catalog.fetch_builds, on_fetched, family)

    def _add_build(self, listbox, build):
        size = "%d MB" % (build.size // 10**6) if build.size else ""
        status, button = self._add_row(listbox, build.name, size)

        def update():
            task = _installations.get(build.name)
            running = task and not task.finished
            if running:
                task.poll()
                status.set_label(task.status)
                button.set_label(_("Cancel"))
                button.set_sensitive(task.can_cancel)
            else:
                installed = build.is_installed
                failed = task.status if task and task.error else ""
                status.set_label(failed or (_("Installed") if installed else size))
                button.set_label(_("Uninstall") if installed else _("Install"))
                button.set_sensitive(installed or bool(build.url))

        def on_clicked(_button):
            task = _installations.get(build.name)
            if task and not task.finished:
                task.cancel()
            elif build.is_installed:
                self._uninstall(build)
            else:
                self._install(build)
            update()

        button.connect("clicked", on_clicked)
        self.rows.append(update)
        update()

    def _install(self, build):
        task = wine_catalog.Installation(build)
        _installations[build.name] = task
        downloads.add(task)

        def on_done(_result, error):
            if error:
                logger.error("Unable to install %s: %s", build.name, error)
            clear_wine_version_cache()

        AsyncCall(task.run, on_done)

    def _uninstall(self, build):
        dialog = QuestionDialog(
            {
                "parent": self,
                "title": _("Uninstall %s?") % build.name,
                "question": _("Games set to use this version will need another one."),
            }
        )
        if dialog.result != Gtk.ResponseType.YES:
            return
        _installations.pop(build.name, None)
        system.remove_folder(build.path, completion_function=clear_wine_version_cache)

    def _add_steam_page(self, stack):
        listbox = self._add_page(stack, "proton", "Proton")
        self._add_message(listbox, _("Valve's Proton is installed and removed by Steam."))
        for name, appid in wine_catalog.STEAM_PROTONS:
            self._add_steam_build(listbox, name, appid)

    def _add_steam_build(self, listbox, name, appid):
        status, button = self._add_row(listbox, name, "")
        installed = wine_catalog.steam_proton_installed(name)
        status.set_label(_("Installed") if installed else "")
        button.set_label(_("Uninstall in Steam") if installed else _("Install with Steam"))
        action = "uninstall" if installed else "install"
        button.connect("clicked", lambda _b: open_uri("steam://%s/%d" % (action, appid)))

    def _refresh(self):
        for update in self.rows:
            update()
        return True
