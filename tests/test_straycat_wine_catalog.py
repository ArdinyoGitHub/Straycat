import hashlib
import os
import tarfile
import tempfile
from unittest import TestCase
from unittest.mock import patch

from lutris import settings
from lutris.straycat import downloads, view_filter, wine_catalog


def release(*names, prerelease=False):
    assets = [{"name": n, "browser_download_url": "https://x/" + n, "size": 1} for n in names]
    return {"prerelease": prerelease, "assets": assets}


class TestCatalog(TestCase):
    def names(self, key, *releases):
        family = next(f for f in wine_catalog.FAMILIES if f.key == key)
        return [b.name for b in wine_catalog.parse_releases(family, list(releases))]

    def test_asset_names(self):
        self.assertEqual(
            self.names(
                "proton-ge",
                release("GE-Proton11-2-aarch64.tar.gz", "GE-Proton11-2-x86_64.tar.gz", "GE-Proton11-2-x86_64.sha512sum"),
                release("GE-Proton10-34.tar.gz"),
            ),
            ["GE-Proton11-2-x86_64", "GE-Proton10-34"],
        )
        self.assertEqual(
            self.names(
                "proton-cachyos",
                release("proton-cachyos-11.0-slr-x86_64_v3.tar.xz", "proton-cachyos-11.0-slr-x86_64.tar.xz"),
                release("proton-cachyos-12-x86_64.tar.xz", prerelease=True),
            ),
            ["proton-cachyos-11.0-slr-x86_64"],
        )
        self.assertEqual(self.names("wine-ge", release("wine-lutris-GE-Proton8-26-x86_64.tar.xz")), ["wine-ge-8-26-x86_64"])
        self.assertEqual(
            self.names("wine", release("wine-11.0-amd64.tar.xz", "wine-11.0-amd64-wow64.tar.xz", "wine-11.0-staging-amd64.tar.xz")),
            ["wine-11.0-x86_64", "wine-11.0-staging-x86_64"],
        )

    def install(self, digest=None):
        with tempfile.TemporaryDirectory() as temp:
            os.makedirs(os.path.join(temp, "src", "top", "bin"))
            open(os.path.join(temp, "src", "top", "bin", "wine"), "w").close()
            archive = os.path.join(temp, "build.tar.xz")
            with tarfile.open(archive, "w:xz") as tar:
                tar.add(os.path.join(temp, "src", "top"), "top")
            with open(archive, "rb") as f:
                good = "sha256:" + hashlib.sha256(f.read()).hexdigest()
            build = wine_catalog.Build("wine-1-x86_64", "file://" + archive, 1, digest or good)
            with patch.object(settings, "WINE_DIR", os.path.join(temp, "wine")):
                with patch.object(settings, "CACHE_DIR", os.path.join(temp, "cache")):
                    task = wine_catalog.Installation(build)
                    try:
                        task.run()
                    except RuntimeError:
                        pass
                    return task, os.path.isfile(os.path.join(build.path, "bin", "wine")), os.listdir(settings.CACHE_DIR)

    def test_install(self):
        task, installed, cache = self.install()
        self.assertTrue(installed, task.status)
        self.assertEqual(cache, [])

    def test_damaged_download_is_not_installed(self):
        task, installed, cache = self.install("sha256:00")
        self.assertFalse(installed)
        self.assertIn("checksum", task.error)
        self.assertEqual(cache, [])

    def test_task_list_puts_running_first(self):
        downloads.clear_finished()
        done = downloads.add(downloads.Task("a"))
        done.finish("Completed")
        running = downloads.add(downloads.Task("b"))
        self.assertEqual(downloads.get_tasks()[:2], [running, done])
        running.finish("Completed")
        downloads.clear_finished()
        self.assertEqual(downloads.get_tasks(), [])


class TestViewFilter(TestCase):
    def test_hidden_platforms_include_other(self):
        store = {}
        with patch.object(settings, "read_setting", lambda k, *a, **kw: store.get(k, "")):
            with patch.object(settings, "write_setting", lambda k, v, *a: store.__setitem__(k, v)):
                view_filter.show_platform(view_filter.OTHER, False)
                self.assertEqual(view_filter.hidden_platforms(), {view_filter.OTHER})
                view_filter.show_platform("Linux", False)
                games = [{"platform": "Linux"}, {"platform": None}, {"platform": "Windows"}]
                with patch.object(view_filter, "favorites_only", lambda: False):
                    self.assertEqual(view_filter.apply(games), [{"platform": "Windows"}])
