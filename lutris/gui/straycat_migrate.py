"""Asks to bring over the games of another installed launcher."""

from gettext import gettext as _
from gettext import ngettext

from gi.repository import Gio, Gtk

from lutris.gui.dialogs import ErrorDialog, NoticeDialog, QuestionDialog
from lutris.straycat import heroic_import, lutris_import, portable
from lutris.util.jobs import AsyncCall

SOURCES = {"Lutris": lutris_import, "Heroic": heroic_import}


def import_launcher(name, parent):
    source = SOURCES[name]
    installations = source.find_installations()
    try:
        count = sum(len(installation.games()) for installation in installations)
    except Exception as ex:
        ErrorDialog(_("The %s library cannot be read: %s") % (name, ex), parent=parent)
        return
    if not count:
        NoticeDialog(_("No %s games were found on this computer.") % name, parent=parent)
        return

    question = QuestionDialog(
        {
            "parent": parent,
            "title": _("Import from %s") % name,
            "question": ngettext(
                "%(count)d game was found in %(name)s. Add it to Straycat?",
                "%(count)d games were found in %(name)s. Add them to Straycat?",
                count,
            )
            % {"count": count, "name": name}
            + "\n\n"
            + _("%s is not changed. Games, prefixes and saves stay where they are.") % name,
        }
    )
    if question.result != Gtk.ResponseType.YES:
        return

    def done(results, error):
        if error:
            ErrorDialog(_("The import failed: %s") % error, parent=parent)
            return
        window = getattr(Gio.Application.get_default(), "window", None)
        if window:
            window.refresh_view()
        portable.autosave()
        message = _("Added: %d\nAlready in the library: %d") % (
            sum(r.added for r in results),
            sum(r.present for r in results),
        )
        missing = [title for r in results for title in r.missing]
        failed = [line for r in results for line in r.failed]
        if missing:
            message += "\n\n" + _("Added, but the executable was not found:") + "\n" + "\n".join(missing)
        if failed:
            message += "\n\n" + _("Failed:") + "\n" + "\n".join(failed)
        NoticeDialog(message, parent=parent)

    AsyncCall(lambda: [source.import_from(i) for i in installations], done)
