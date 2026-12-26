from gettext import gettext as _
from typing import TYPE_CHECKING

from gi.repository import Gtk

from lutris.config import LutrisConfig
from lutris.gui.config.game_common import GameDialogCommon
from lutris.gui.dialogs import ErrorDialog
from lutris.gui.straycat_prefix import PrefixChooser
from lutris.straycat import library
from lutris.util.strings import slugify

if TYPE_CHECKING:
    from lutris.game import Game


class AddGameDialog(GameDialogCommon):
    """Add game dialog class."""

    def __init__(self, parent: "Gtk.Widget", game: "Game | None" = None, runner: str | None = None):
        super().__init__(_("Add a new game"), config_level="game", parent=parent)
        self.game = game
        self.saved = False

        self.lutris_config = LutrisConfig(
            runner_slug=game.runner_name if game else runner,
            level="game",
        )
        self.build_notebook()
        self.build_tabs()

        self.prefix_chooser = None
        if not game:
            self.prefix_box = Gtk.Box(spacing=12, margin_start=12, margin_end=12)
            self.prefix_box.append(Gtk.Label(label=_("Wine prefix")))
            self.prefix_chooser = PrefixChooser()
            self.prefix_box.append(self.prefix_chooser)
            self.info_box.insert_child_after(self.prefix_box, self.info_box.runner_dropdown.get_parent())
            self.info_box.runner_dropdown.connect("changed", self._update_prefix_box)
            self._update_prefix_box()
        if self.info_box:
            self.info_box.grab_focus()

    def _update_prefix_box(self, *_args):
        self.prefix_box.set_visible(self.info_box.runner_dropdown.get_active_id() == "wine")

    def on_save(self, button):
        # A prefix typed under "Game options" wins over the drop-down
        if (
            self.prefix_chooser
            and self.runner_name == "wine"
            and not self.lutris_config.game_config.get("prefix")
            and self.is_valid()  # otherwise the base class reports the problem
        ):
            prefix = self.prefix_chooser.path_for(slugify(self.info_box.name_entry.get_text()))
            try:
                library.prepare_prefix(prefix)
            except OSError as ex:
                ErrorDialog(_("The Wine prefix folder cannot be used: %s") % ex, parent=self)
                return None
            self.lutris_config.raw_game_config["prefix"] = prefix
            self.lutris_config.update_cascaded_config()
        return super().on_save(button)
