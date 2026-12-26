"""Drop-down for choosing which Wine prefix a game uses."""

import os
from gettext import gettext as _

from gi.repository import Gio, GLib, Gtk

from lutris.straycat import prefixes

SEPARATE = "separate"


class PrefixChooser(Gtk.DropDown):
    def __init__(self, on_changed=None):
        super().__init__(model=Gtk.StringList(), hexpand=True)
        self._on_changed = on_changed
        shared = prefixes.shared()
        self.values = [SEPARATE, shared]
        labels = [_("Separate prefix for this game"), _("Shared prefix")]
        for path, names in sorted(prefixes.used().items(), key=lambda item: item[1][0].lower()):
            if path != shared:
                extra = " (+%d)" % (len(names) - 1) if len(names) > 1 else ""
                self.values.append(path)
                labels.append(_("Same as %s") % (names[0] + extra))
        labels.append(_("Other folder..."))
        for label in labels:
            self.get_model().append(label)
        self._previous = 0
        self._update_tooltip()
        self.connect("notify::selected", self._on_selected)

    def _update_tooltip(self):
        index = self.get_selected()
        if index >= len(self.values):
            return
        if self.values[index] == SEPARATE:
            self.set_tooltip_text(os.path.join(prefixes.root(), "<%s>" % _("game name")))
        else:
            self.set_tooltip_text(self.values[index])

    def _on_selected(self, *_args):
        if self.get_selected() >= len(self.values):  # "Other folder..."
            Gtk.FileDialog(title=_("Choose a Wine prefix")).select_folder(self.get_root(), None, self._on_folder)
            return
        self._previous = self.get_selected()
        self._update_tooltip()
        if self._on_changed:
            self._on_changed(self)

    def _on_folder(self, dialog, result):
        try:
            path = dialog.select_folder_finish(result).get_path()
        except GLib.Error:
            path = None  # cancelled
        if path:
            self.select(path)
        else:
            self.set_selected(self._previous)

    def select(self, value):
        """Selects SEPARATE or a prefix path, adding the path if it is not listed."""
        if value not in self.values:
            self.get_model().splice(len(self.values), 0, [value])
            self.values.append(value)
        self.set_selected(self.values.index(value))

    @property
    def value(self):
        index = self.get_selected()
        return self.values[index] if index < len(self.values) else self.values[self._previous]

    def path_for(self, slug):
        return prefixes.separate(slug) if self.value == SEPARATE else self.value
