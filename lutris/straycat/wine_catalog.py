"""Wine and Proton builds Straycat can list, install and remove."""

import hashlib
import os
import re
import shutil
from dataclasses import dataclass
from gettext import gettext as _

from lutris import settings
from lutris.straycat import downloads
from lutris.util import http
from lutris.util.downloader import SimpleDownloader
from lutris.util.extract import extract_archive
from lutris.util.wine import proton

RELEASES_API = "https://api.github.com/repos/%s/releases?per_page=30"


@dataclass(frozen=True)
class Family:
    key: str
    title: str
    repo: str
    patterns: tuple  # (asset name regex, folder name template); the first group fills the template


FAMILIES = (
    Family(
        "proton-ge",
        "Proton-GE",
        "GloriousEggroll/proton-ge-custom",
        ((r"^(GE-Proton\d+-\d+(?:-x86_64)?)\.tar\.gz$", "{}"),),
    ),
    Family(
        "proton-cachyos",
        "Proton-CachyOS",
        "CachyOS/proton-cachyos",
        ((r"^(proton-cachyos-.+-x86_64)\.tar\.xz$", "{}"),),
    ),
    Family(
        "wine-ge",
        "Wine-GE",
        "GloriousEggroll/wine-ge-custom",
        ((r"^wine-lutris-GE-Proton([\d-]+)-x86_64\.tar\.xz$", "wine-ge-{}-x86_64"),),
    ),
    Family(
        "wine",
        "Wine",
        "Kron4ek/Wine-Builds",
        (
            (r"^wine-([\d.]+(?:-rc\d+)?)-amd64\.tar\.xz$", "wine-{}-x86_64"),
            (r"^wine-([\d.]+(?:-rc\d+)?-staging)-amd64\.tar\.xz$", "wine-{}-x86_64"),
        ),
    ),
)

# Valve publishes Proton through Steam only: (name, Steam app id)
STEAM_PROTONS = (
    ("Proton - Experimental", 1493710),
    ("Proton 11.0", 4628710),
    ("Proton 10.0", 3658110),
    ("Proton 9.0 (Beta)", 2805730),
)


@dataclass(frozen=True)
class Build:
    name: str  # folder name once installed
    url: str
    size: int
    digest: str  # "sha256:..." or ""

    @property
    def path(self) -> str:
        return os.path.join(settings.WINE_DIR, self.name)

    @property
    def is_installed(self) -> bool:
        return os.path.isdir(self.path)


def parse_releases(family: Family, releases: list) -> list[Build]:
    builds = []
    for release in releases:
        if release.get("prerelease") or release.get("draft"):
            continue
        for pattern, template in family.patterns:
            for asset in release.get("assets", []):
                match = re.match(pattern, asset["name"])
                if match:
                    builds.append(
                        Build(
                            template.format(match.group(1)),
                            asset["browser_download_url"],
                            asset.get("size") or 0,
                            asset.get("digest") or "",
                        )
                    )
                    break
    return builds


def fetch_builds(family: Family) -> list[Build]:
    return parse_releases(family, http.Request(RELEASES_API % family.repo).get().json)


def installed_only(family: Family, listed: list[Build]) -> list[Build]:
    """Installed builds of a family that the release list no longer has."""
    if not os.path.isdir(settings.WINE_DIR):
        return []
    prefix = {"proton-ge": "GE-Proton", "proton-cachyos": "proton-cachyos", "wine-ge": "wine-ge-"}.get(family.key, "wine-")
    names = {b.name for b in listed}
    return [
        Build(name, "", 0, "")
        for name in sorted(os.listdir(settings.WINE_DIR), reverse=True)
        if name.startswith(prefix)
        and name not in names
        and not name.endswith(".partial")
        and not (family.key == "wine" and name.startswith("wine-ge-"))
    ]


def steam_proton_installed(name: str) -> bool:
    return name.replace(" (Beta)", "") in {v.replace(" (Beta)", "") for v in proton.get_proton_versions()}


def _checksum(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as archive:
        for block in iter(lambda: archive.read(1 << 20), b""):
            digest.update(block)
    return "sha256:" + digest.hexdigest()


class Installation(downloads.Task):
    """Downloads, checks and unpacks one build. Call run() on a worker thread."""

    def __init__(self, build: Build) -> None:
        super().__init__(build.name, cancel=self._stop)
        self.build = build
        self.cancelled = False
        self.error = ""
        self.archive = os.path.join(settings.CACHE_DIR, os.path.basename(build.url))
        self.downloader = SimpleDownloader(build.url, self.archive, overwrite=True)
        self.downloader.listed = False
        self.unpacking = False

    @property
    def can_cancel(self) -> bool:
        return not self.finished and not self.unpacking

    def _stop(self) -> None:
        self.cancelled = True
        self.downloader.cancel()

    def poll(self) -> None:
        if not self.finished and not self.unpacking:
            done, total = self.downloader.downloaded_size, self.downloader.full_size or self.build.size
            self.update(downloads.describe_bytes(done, total), min(done / total, 1.0) if total else None)

    def run(self) -> None:
        partial = self.build.path + ".partial"
        try:
            os.makedirs(settings.CACHE_DIR, exist_ok=True)
            os.makedirs(settings.WINE_DIR, exist_ok=True)
            if not self.cancelled:
                self.downloader.start()
                completed = self.downloader.join()
                if not completed and not self.cancelled:
                    raise RuntimeError(str(self.downloader.error or _("Download failed")))
            if self.cancelled:
                self.finish(_("Cancelled"))
                return
            self.unpacking = True
            self.update(_("Checking…"))
            if self.build.digest.startswith("sha256:") and _checksum(self.archive) != self.build.digest:
                raise RuntimeError(_("The download is damaged (checksum mismatch)"))
            self.update(_("Extracting…"))
            shutil.rmtree(partial, ignore_errors=True)
            extract_archive(self.archive, partial)
            os.rename(partial, self.build.path)
            self.finish(_("Installed"))
        except Exception as ex:
            self.error = str(ex)
            self.finish(_("Failed: %s") % ex)
            raise
        finally:
            shutil.rmtree(partial, ignore_errors=True)
            if os.path.exists(self.archive):
                os.remove(self.archive)
