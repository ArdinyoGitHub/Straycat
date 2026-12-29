"""Straycat's header bar popovers: the download manager and the library filter."""

from gettext import gettext as _

from gi.repository import GLib, Gtk

from lutris import settings
from lutris.database import games as games_db
from lutris.straycat import downloads, view_filter


class DownloadsPopover(Gtk.Popover):
    def __init__(self, button: Gtk.MenuButton):
        super().__init__()
        self.button = button
        self.rows: dict = {}  # task -> (row, status label, bar, cancel button)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, width_request=360)
        self.empty = Gtk.Label(label=_("Nothing is being downloaded"), margin_top=12, margin_bottom=12)
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        scrolled = Gtk.ScrolledWindow(
            child=self.list, propagate_natural_height=True, max_content_height=360, hscrollbar_policy=2
        )
        self.clear = Gtk.Button(label=_("Clear finished"), halign=Gtk.Align.END)
        self.clear.connect("clicked", lambda _b: (downloads.clear_finished(), self.refresh()))
        for child in (self.empty, scrolled, self.clear):
            box.append(child)
        self.set_child(box)
        GLib.timeout_add(500, self.refresh)

    def _make_row(self, task):
        row = Gtk.Box(spacing=8)
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
        column.append(Gtk.Label(label=task.name, xalign=0, ellipsize=2, max_width_chars=36))
        status = Gtk.Label(xalign=0, ellipsize=3, max_width_chars=36)
        status.add_css_class("dim-label")
        bar = Gtk.ProgressBar()
        column.append(status)
        column.append(bar)
        cancel = Gtk.Button(icon_name="process-stop-symbolic", valign=Gtk.Align.CENTER, tooltip_text=_("Cancel"))
        cancel.connect("clicked", lambda _b: task.cancel())
        row.append(column)
        row.append(cancel)
        return row, status, bar, cancel

    def refresh(self):
        tasks = downloads.get_tasks()
        if any(not t.finished for t in tasks):
            self.button.add_css_class("suggested-action")
        else:
            self.button.remove_css_class("suggested-action")
        if not self.get_visible():
            return True

        for task in list(self.rows):
            if task not in tasks:
                self.list.remove(self.rows.pop(task)[0])
        previous = None
        for task in tasks:
            if task not in self.rows:
                self.rows[task] = self._make_row(task)
                self.list.append(self.rows[task][0])
            row, status, bar, cancel = self.rows[task]
            self.list.reorder_child_after(row, previous)
            previous = row
            status.set_label(task.status)
            bar.set_visible(not task.finished)
            if task.fraction is None:
                bar.pulse()
            else:
                bar.set_fraction(task.fraction)
            cancel.set_visible(task.can_cancel)
        self.empty.set_visible(not tasks)
        self.clear.set_visible(any(t.finished for t in tasks))
        return True


class FilterPopover(Gtk.Popover):
    """Which games the library shows. 'on_changed' is called after any change."""

    def __init__(self, button: Gtk.MenuButton, on_changed):
        super().__init__()
        self.button = button
        self.on_changed = on_changed
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_start=6, margin_end=6)
        self.set_child(self.box)
        self.connect("show", lambda _p: self.rebuild())
        self.mark()

    def mark(self):
        if view_filter.is_active():
            self.button.add_css_class("suggested-action")
        else:
            self.button.remove_css_class("suggested-action")

    def _changed(self):
        self.mark()
        self.on_changed()

    def _check(self, label, active, apply):
        check = Gtk.CheckButton(label=label, active=active)

        def on_toggled(button):
            apply(button.get_active())
            self._changed()

        check.connect("toggled", on_toggled)
        self.box.append(check)

    def rebuild(self):
        while child := self.box.get_first_child():
            self.box.remove(child)

        hidden = view_filter.hidden_platforms()
        platforms = {view_filter.platform_of(game) for game in games_db.get_games()} | hidden
        for platform in sorted(platforms, key=lambda p: (p == view_filter.OTHER, p.casefold())):
            label = _("Other") if platform == view_filter.OTHER else platform
            self._check(label, platform not in hidden, lambda on, p=platform: view_filter.show_platform(p, on))
        self.box.append(Gtk.Separator())
        self._check(
            _("Show hidden"),
            view_filter.show_hidden(),
            lambda on: settings.write_setting(view_filter.SHOW_HIDDEN, on),
        )
        self._check(
            _("Show favourites only"),
            view_filter.favorites_only(),
            lambda on: settings.write_setting(view_filter.FAVORITES_ONLY, on),
        )
        installed = Gtk.CheckButton(label=_("Show installed only"), action_name="win.show-installed-only")
        self.box.append(installed)
        self.box.append(Gtk.Separator())
        reset = Gtk.Button(label=_("Reset"), halign=Gtk.Align.CENTER)
        reset.connect("clicked", self.on_reset)
        self.box.append(reset)

    def on_reset(self, _button):
        view_filter.reset()
        self.button.activate_action("win.show-installed-only-off", None)
        self.rebuild()
        self._changed()
