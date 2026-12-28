import os
import tempfile
from unittest import TestCase

from lutris.straycat import desktop_entry


class TestDesktopEntry(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = os.path.realpath(temp.name)

    def make(self, name, text=""):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as file:
            file.write(text)
        return path

    def shortcut(self, body, name="game.desktop"):
        return self.make(name, "[Desktop Entry]\n" + body)

    def test_linux_command_with_quotes_arguments_and_field_codes(self):
        exe = self.make("My Game/run.sh")
        path = self.shortcut(f'Type=Application\nExec="{exe}" --full %U\nPath={self.root}\n')
        self.assertEqual(
            desktop_entry.follow({"exe": path, "args": "-x"}, "linux"),
            {"exe": exe, "args": "--full -x", "working_dir": self.root},
        )

    def test_shortcut_made_by_wine(self):
        exe = self.make("pfx/drive_c/Games/My Game/game.exe")
        line = r"Exec=env WINEPREFIX=" + f'"{self.root}/pfx"' + r" wine C:\\\\Games\\\\My\\ Game\\\\game.exe"
        path = self.shortcut(line + "\n")
        self.assertEqual(
            desktop_entry.follow({"exe": path}, "wine"), {"exe": exe, "prefix": f"{self.root}/pfx"}
        )

    def test_link_and_chain(self):
        exe = self.make("a.exe")
        inner = self.shortcut(f"Type=Link\nURL=file://{exe}\n", "inner.desktop")
        outer = self.shortcut(f"Exec={inner}\n", "outer.desktop")
        self.assertEqual(desktop_entry.follow({"exe": outer}, "wine"), {"exe": exe})

    def test_failures(self):
        loop = os.path.join(self.root, "loop.desktop")
        self.shortcut(f"Exec={loop}\n", "loop.desktop")
        for body_path, runner in (
            (loop, "linux"),
            (self.shortcut("Exec=/nowhere/game\n"), "linux"),
            (self.shortcut("Exec=steam steam://rungameid/1\n", "s.desktop"), "wine"),
        ):
            with self.assertRaises(ValueError):
                desktop_entry.follow({"exe": body_path}, runner)

    def test_other_executables_are_left_alone(self):
        self.assertEqual(desktop_entry.follow({"exe": "/games/a.exe"}, "wine"), {})
