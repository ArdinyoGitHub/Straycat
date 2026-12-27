import os
import tempfile
from unittest import TestCase
from unittest.mock import patch

from lutris.straycat import portable
from lutris.util.test_config import setup_test_environment

setup_test_environment()


class TestLibraryZip(TestCase):
    def test_export_and_import_back(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = os.path.join(temp, "Game", "game.sh")
            os.makedirs(os.path.dirname(exe))
            with open(exe, "w", encoding="utf-8") as out:
                out.write("#!/bin/sh\n")
            game = {"name": "Zip Game", "slug": "zip-game", "runner": "linux", "configpath": "zip-game-1"}
            archive = os.path.join(temp, "library.zip")
            with patch.object(portable, "_local_games", return_value=[dict(game, id=-1)]), patch.object(
                portable, "_config_of", return_value={"game": {"exe": exe}}
            ):
                self.assertEqual(portable.export_zip(archive, temp), 1)
            self.assertEqual(portable.read_zip(archive)["games"][0]["config"]["game"]["exe"], "@games/Game/game.sh")

            with patch.object(portable, "_local_games", return_value=[]), patch.object(
                portable, "_restore_game"
            ) as restore_game:
                result = portable.import_zip(archive)
            self.assertEqual((result.added, result.missing, result.failed), (1, [], []))
            self.assertEqual(restore_game.call_args[0][1]["game"]["exe"], os.path.realpath(exe))
