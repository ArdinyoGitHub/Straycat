"""Folder scan with a confirmation screen for adding non-store games."""

import datetime
import os
import zipfile
from gettext import gettext as _
from gettext import ngettext

from gi.repository import Gio, GLib, Gtk

from lutris import settings
from lutris.gui.dialogs import ErrorDialog, ModelessDialog, NoticeDialog
from lutris.gui.straycat_prefix import PrefixChooser
from lutris.gui.widgets.common import FileChooserEntry
from lutris.services.lutris import download_lutris_media
from lutris.straycat import library, portable, prefixes, scanner
from lutris.util.jobs import AsyncCall
from lutris.util.log import logger
from lutris.util.strings import slugify

FOLDER_SETTING = "straycat_games_folder"


def _refresh_library():
    window = getattr(Gio.Application.get_default(), "window", None)
    if window:
        window.refresh_view()


def _download_covers(slugs):
    for slug in slugs:
        try:
            download_lutris_media(slug)
        except Exception as ex:  # a missing cover must not stop the others
            logger.warning("No cover for %s: %s", slug, ex)


def save_library(folder, parent):
    """Saves the library file into 'folder' and tells the user what happened."""
    if not library.library_games():
        ErrorDialog(_("The library is empty; there is nothing to save."), parent=parent)
        return
    try:
        count = portable.save(folder)
    except (OSError, ValueError, KeyError) as ex:
        ErrorDialog(_("The library file could not be saved: %s") % ex, parent=parent)
        return
    settings.write_setting(FOLDER_SETTING, folder)

    message = ngettext("Saved %d game.", "Saved %d games.", count) % count
    message += "\n" + portable.library_path(folder)
    message += "\n\n" + _("Game saves are not included in this file.")
    paths = [folder] + [prefix for _name, _exe, prefix in library.library_games() if prefix]
    at_risk = sorted({path for path in paths if portable.on_system_drive(path)})
    if at_risk:
        message += "\n\n" + _("These are on the system drive and would be lost if you wipe it:")
        message += "\n" + "\n".join(at_risk)
    NoticeDialog(message, parent=parent)


def _zip_filter():
    zip_filter = Gtk.FileFilter()
    zip_filter.set_name(_("Zip archives"))
    zip_filter.add_pattern("*.zip")
    filters = Gio.ListStore.new(Gtk.FileFilter)
    filters.append(zip_filter)
    return filters


def export_library(window):
    """Saves the library and its pictures as a .zip the user chooses."""
    if not library.library_games():
        ErrorDialog(_("The library is empty; there is nothing to save."), parent=window)
        return

    def chosen(dialog, result):
        try:
            path = dialog.save_finish(result).get_path()
        except GLib.Error:
            return  # cancelled
        if not path.lower().endswith(".zip"):
            path += ".zip"
        folder = settings.read_setting(FOLDER_SETTING)
        try:
            count = portable.export_zip(path, folder if folder and os.path.isdir(folder) else None)
        except (OSError, ValueError, KeyError) as ex:
            ErrorDialog(_("The library could not be exported: %s") % ex, parent=window)
            return
        message = ngettext("Exported %d game.", "Exported %d games.", count) % count
        message += "\n" + path
        message += "\n\n" + _("Game files and saves are not included.")
        NoticeDialog(message, parent=window)

    name = "straycat-library-%s.zip" % datetime.date.today().isoformat()
    Gtk.FileDialog(title=_("Export library"), initial_name=name, filters=_zip_filter()).save(window, None, chosen)


def _show_restored(result, parent):
    message = _("Added: %d\nAlready in the library: %d") % (result.added, result.present)
    if result.missing:
        message += "\n\n" + _("Executable not found:") + "\n" + "\n".join(result.missing)
    if result.failed:
        message += "\n\n" + _("Failed:") + "\n" + "\n".join(result.failed)
    NoticeDialog(message, parent=parent)


def import_library(window):
    """Adds the games of an exported .zip, asking for the games folder if it has moved."""

    def run(path, folder=None):
        try:
            result = portable.import_zip(path, folder)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as ex:
            ErrorDialog(_("The library could not be restored: %s") % ex, parent=window)
            return
        _refresh_library()
        _show_restored(result, window)

    def chosen_zip(dialog, result):
        try:
            path = dialog.open_finish(result).get_path()
        except GLib.Error:
            return  # cancelled
        try:
            old_folder = portable.read_zip(path)["games_folder"]
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as ex:
            ErrorDialog(_("The library could not be restored: %s") % ex, parent=window)
            return
        if os.path.isdir(old_folder):
            run(path)
            return

        def chosen_folder(folder_dialog, folder_result):
            try:
                folder = folder_dialog.select_folder_finish(folder_result).get_path()
            except GLib.Error:
                return  # cancelled
            run(path, folder)

        Gtk.FileDialog(title=_("Choose your games folder")).select_folder(window, None, chosen_folder)

    Gtk.FileDialog(title=_("Import library"), filters=_zip_filter()).open(window, None, chosen_zip)


class CandidateRow(Gtk.ListBoxRow):
    """One scanned game: include checkbox, editable title and exe choice."""

    def __init__(self, candidate, on_toggled):
        super().__init__(activatable=False, selectable=False)
        self.candidate = candidate
        self.exes = list(candidate.exes)
        usable = candidate.kind in (scanner.GAME, scanner.CHECK) and not candidate.in_library

        box = Gtk.Box(spacing=12, margin_top=8, margin_bottom=8, margin_start=12, margin_end=12)
        self.set_child(box)

        self.check = Gtk.CheckButton(active=candidate.selected_by_default, sensitive=usable)
        self.check.set_valign(Gtk.Align.CENTER)
        self.check.connect("toggled", on_toggled)
        box.append(self.check)

        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        box.append(column)

        self.title_entry = Gtk.Entry(text=candidate.in_library or candidate.title, sensitive=usable)
        column.append(self.title_entry)

        line = Gtk.Box(spacing=6)
        column.append(line)
        self.dropdown = Gtk.DropDown(model=Gtk.StringList(), hexpand=True, sensitive=usable)
        for exe in self.exes:
            self.dropdown.get_model().append(self._display(exe))
        line.append(self.dropdown)

        browse = Gtk.Button.new_from_icon_name("document-open-symbolic")
        browse.set_tooltip_text(_("Choose another executable"))
        browse.set_sensitive(usable)
        browse.connect("clicked", self._on_browse)
        line.append(browse)

        self.prefix = PrefixChooser()
        self.prefix.set_sensitive(usable)
        column.append(self.prefix)

        note = self._note()
        if note:
            label = Gtk.Label(label=note, xalign=0, wrap=True)
            label.add_css_class("dim-label")
            column.append(label)

    def _display(self, exe):
        return os.path.relpath(exe, self.candidate.folder)

    def _note(self):
        candidate = self.candidate
        folder = os.path.basename(candidate.folder)
        if candidate.in_library:
            return _("%s: already in the library") % folder
        if candidate.kind == scanner.INSTALLER_ONLY:
            return _("%s: needs installing first (use the executable installer)") % folder
        if candidate.kind == scanner.NOTHING:
            return _("%s: no executable found") % folder
        if candidate.duplicate_of:
            return _("%s: looks like a copy of the game in %s") % (folder, candidate.duplicate_of)
        if candidate.kind == scanner.CHECK:
            return _("%s: please check the executable before including it") % folder
        return folder

    def _on_browse(self, _button):
        dialog = Gtk.FileDialog(title=_("Choose executable"))
        dialog.set_initial_folder(Gio.File.new_for_path(self.candidate.folder))
        dialog.open(self.get_root(), None, self._on_browsed)

    def _on_browsed(self, dialog, result):
        try:
            path = dialog.open_finish(result).get_path()
        except GLib.Error:
            return  # cancelled
        if path:
            self.set_exe(path)

    def set_exe(self, path):
        if path not in self.exes:
            self.exes.append(path)
            self.dropdown.get_model().append(self._display(path))
        self.dropdown.set_selected(self.exes.index(path))

    @property
    def included(self):
        return self.check.get_sensitive() and self.check.get_active()

    @property
    def title(self):
        return self.title_entry.get_text().strip()

    @property
    def exe(self):
        return self.exes[self.dropdown.get_selected()]


class ScanFolderDialog(ModelessDialog):
    def __init__(self, parent=None, **kwargs):
        super().__init__(title=_("Scan a folder for games"), parent=parent, use_header_bar=True, **kwargs)
        self.set_default_size(720, 640)
        self.rows = []

        self.add_button(_("Close"), Gtk.ResponseType.CLOSE)
        self.add_games_button = Gtk.Button(label=_("Add games"), sensitive=False)
        self.add_games_button.add_css_class("suggested-action")
        self.add_games_button.connect("clicked", self._on_add)
        self.get_header_bar().pack_end(self.add_games_button)

        content = self.get_content_area()
        content.set_spacing(12)
        for side in ("top", "bottom", "start", "end"):
            getattr(content, "set_margin_%s" % side)(12)

        grid = Gtk.Grid(row_spacing=6, column_spacing=12)
        content.append(grid)
        self.folder_chooser = FileChooserEntry(
            title=_("Games folder"),
            action=Gtk.FileChooserAction.SELECT_FOLDER,
            text=settings.read_setting(FOLDER_SETTING) or None,
        )
        self.prefix_folder = FileChooserEntry(
            title=_("Prefix folder"),
            action=Gtk.FileChooserAction.SELECT_FOLDER,
            text=prefixes.root(),
            warn_if_ntfs=True,
        )
        self.default_prefix = PrefixChooser(on_changed=self._on_default_prefix)
        for index, (text, chooser) in enumerate(
            (
                (_("Games folder"), self.folder_chooser),
                (_("Prefix folder"), self.prefix_folder),
                (_("Prefix for new games"), self.default_prefix),
            )
        ):
            grid.attach(Gtk.Label(label=text, xalign=0), 0, index, 1, 1)
            chooser.set_hexpand(True)
            grid.attach(chooser, 1, index, 1, 1)
        self.prefix_folder.connect("changed", self._on_prefix_folder)

        saved = Gtk.Box(spacing=6)
        content.append(saved)
        self.saved_label = Gtk.Label(xalign=0, hexpand=True, wrap=True)
        saved.append(self.saved_label)
        self.restore_button = Gtk.Button(label=_("Restore"))
        self.restore_button.connect("clicked", self._on_restore)
        saved.append(self.restore_button)
        self.save_button = Gtk.Button(label=_("Save library file"))
        self.save_button.connect("clicked", self._on_save)
        saved.append(self.save_button)
        import_button = Gtk.Button(label=_("Import .zip"))
        import_button.connect("clicked", lambda _button: import_library(self))
        saved.append(import_button)

        self.scan_button = Gtk.Button(label=_("Scan"), halign=Gtk.Align.END)
        self.scan_button.connect("clicked", self.scan)
        content.append(self.scan_button)

        self.status = Gtk.Label(label=_("Each subfolder is treated as one game."), xalign=0, wrap=True)
        content.append(self.status)

        self.listbox = Gtk.ListBox()
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_child(self.listbox)
        frame = Gtk.Frame()
        frame.set_child(scroll)
        content.append(frame)

        self.folder_chooser.connect("changed", self._update_saved)
        self._update_saved()

    def _on_default_prefix(self, chooser):
        for row in self.rows:
            row.prefix.select(chooser.value)

    def _on_prefix_folder(self, *_args):
        path = os.path.expanduser(self.prefix_folder.get_text().strip())
        if os.path.isabs(path):
            prefixes.set_root(path)

    def _folder(self):
        folder = os.path.expanduser(self.folder_chooser.get_text().strip())
        return folder if os.path.isdir(folder) else None

    def _update_saved(self, *_args):
        folder = self._folder()
        data, error = None, None
        if folder:
            try:
                data = portable.read(folder)
            except (OSError, ValueError, KeyError) as ex:
                error = ex
        count = len(data.get("games", [])) if data else 0
        if error:
            text = _("The saved library cannot be read: %s") % error
        elif data:
            text = ngettext(
                "This folder has a saved library (%d game).", "This folder has a saved library (%d games).", count
            ) % count
        else:
            text = _("No saved library in this folder.")
        self.saved_label.set_text(text)
        self.restore_button.set_sensitive(bool(data))
        self.save_button.set_sensitive(bool(folder) and not error)

    def _on_save(self, _button):
        save_library(self._folder(), self)
        self._update_saved()

    def _on_restore(self, _button):
        folder = self._folder()
        try:
            result = portable.restore(folder)
        except (OSError, ValueError, KeyError) as ex:
            ErrorDialog(_("The library could not be restored: %s") % ex, parent=self)
            return
        settings.write_setting(FOLDER_SETTING, folder)
        _refresh_library()

        _show_restored(result, self)

    def scan(self, *_args):
        folder = os.path.expanduser(self.folder_chooser.get_text().strip())
        if not os.path.isdir(folder):
            ErrorDialog(_("Choose an existing games folder."), parent=self)
            return
        self._set_busy(True)
        self.status.set_text(_("Scanning..."))
        AsyncCall(library.scan_library, self._on_scanned, folder)

    def _on_scanned(self, candidates, error):
        self._set_busy(False)
        while (row := self.listbox.get_row_at_index(0)) is not None:
            self.listbox.remove(row)
        self.rows = []
        if error:
            self.status.set_text(_("Scan failed: %s") % error)
            return
        settings.write_setting(FOLDER_SETTING, os.path.expanduser(self.folder_chooser.get_text().strip()))
        # Games that can be added come first, the ones already in the library last
        def order(c):
            return (c.in_library is not None, c.kind not in (scanner.GAME, scanner.CHECK))

        for candidate in sorted(candidates, key=order):
            row = CandidateRow(candidate, self._update_count)
            row.prefix.select(self.default_prefix.value)
            self.rows.append(row)
            self.listbox.append(row)
        self._update_count()

    def _set_busy(self, busy):
        self.scan_button.set_sensitive(not busy)
        if busy:
            self.add_games_button.set_sensitive(False)

    def _update_count(self, *_args):
        count = sum(row.included for row in self.rows)
        self.add_games_button.set_sensitive(count > 0)
        self.status.set_text(
            ngettext("%d game selected", "%d games selected", count) % count
            + " / "
            + ngettext("%d found", "%d found", len(self.rows)) % len(self.rows)
        )

    def _on_add(self, _button):
        chosen = [row for row in self.rows if row.included]
        if any(not row.title for row in chosen):
            ErrorDialog(_("Every selected game needs a name."), parent=self)
            return
        folder = self._folder()
        slugs = []
        try:
            for row in chosen:
                prefix = row.prefix.path_for(slugify(row.title))
                library.prepare_prefix(prefix)
                slugs.append(library.add_local_game(row.title, row.exe, prefix))
        except OSError as ex:
            ErrorDialog(_("The Wine prefix folder cannot be used: %s") % ex, parent=self)
            return
        finally:
            _refresh_library()  # show what was added even if a later game failed

        def covers_done(*_args):
            _refresh_library()
            portable.autosave(folder)  # after the covers, so they are saved too

        AsyncCall(_download_covers, covers_done, slugs)
        self.destroy()
