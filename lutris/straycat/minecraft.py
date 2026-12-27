"""Minecraft instances of other launchers, played through Prism Launcher.

Instance folders are only linked, never copied or moved, so mods and worlds stay
where they are and the launcher that made them keeps working. Prism Launcher is
not shipped with Straycat: the Minecraft source installs it on request.
"""

import configparser
import hashlib
import json
import os
import shutil
import urllib.request
from dataclasses import dataclass
from datetime import datetime

from lutris import settings
from lutris.util import http
from lutris.util.log import logger

RELEASE_API = "https://api.github.com/repos/PrismLauncher/PrismLauncher/releases/latest"
SEARCH_DEPTH = 6
# Folders that are huge and never hold a launcher's instances
SKIPPED_DIRS = {".cache", ".git", ".snapshots", ".trash", "node_modules", "steamapps", "drive_c", "$recycle.bin", "windows"}

# mod loader name -> Prism component. The names are the prefixes CurseForge uses.
LOADERS = {
    "neoforge": "net.neoforged",
    "forge": "net.minecraftforge",
    "fabric": "net.fabricmc.fabric-loader",
    "quilt": "org.quiltmc.quilt-loader",
}


@dataclass
class Instance:
    folder: str
    name: str
    minecraft: str = ""  # game version
    loader: str = ""  # a key of LOADERS, empty for plain Minecraft
    loader_version: str = ""
    kind: str = "curseforge"  # or "prism", for instances Prism can open as they are
    memory: int = 0  # MiB, 0 when the instance does not ask for any
    playtime: float = 0.0  # hours
    lastplayed: int = 0
    picture: str = ""  # path or URL

    @property
    def appid(self) -> str:
        return hashlib.sha1(os.path.realpath(self.folder).encode()).hexdigest()[:16]


# Finding instances


def default_roots() -> list:
    user = os.path.basename(os.path.expanduser("~"))
    places = [os.path.expanduser("~"), "/run/media/%s" % user, "/media/%s" % user, "/mnt"]
    return [p for p in places if os.path.isdir(p)]


def find_instance_folders(roots=None) -> list:
    """Every folder called 'instances', in any letter case."""
    found = []
    for root in roots or default_roots():
        for path, dirs, _files in os.walk(root):
            depth = 0 if path == root else os.path.relpath(path, root).count(os.sep) + 1
            matches = [d for d in dirs if d.casefold() == "instances"]
            found += [os.path.join(path, d) for d in matches]
            dirs[:] = [
                d for d in dirs if depth < SEARCH_DEPTH - 1 and d not in matches and d.casefold() not in SKIPPED_DIRS
            ]
    return sorted(set(found))


def find_instances(roots=None) -> list:
    instances = {}
    for parent in find_instance_folders(roots):
        try:
            entries = sorted(e.path for e in os.scandir(parent) if e.is_dir())
        except OSError:
            continue
        for folder in entries:
            # Instances Straycat linked into Prism would otherwise show up twice
            if os.path.islink(os.path.join(folder, "minecraft")):
                continue
            try:
                instance = read_instance(folder)
            except (OSError, ValueError, KeyError, TypeError, AttributeError, configparser.Error) as ex:
                logger.warning("Unreadable Minecraft instance %s: %s", folder, ex)
                continue
            if instance:
                instances[instance.appid] = instance
    return list(instances.values())


def read_instance(folder: str):
    """The instance in 'folder', or None if it is not one that can be launched."""
    if os.path.isfile(os.path.join(folder, "minecraftinstance.json")):
        return _read_curseforge(folder)
    if os.path.isfile(os.path.join(folder, "mmc-pack.json")):
        return _read_prism(folder)
    return None


def _timestamp(text) -> int:
    if not text or text.startswith("0001"):
        return 0
    return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())


def _read_curseforge(folder: str):
    with open(os.path.join(folder, "minecraftinstance.json"), encoding="utf-8") as json_file:
        data = json.load(json_file)
    minecraft = data.get("gameVersion") or ""
    if not minecraft:
        return None
    full_name = (data.get("baseModLoader") or {}).get("name") or ""
    loader, _sep, version = full_name.partition("-")
    if full_name and loader not in LOADERS:
        logger.warning("Unknown mod loader %s in %s", full_name, folder)
        return None
    if loader == "neoforge":
        version = full_name.partition("-")[2]
    elif loader:
        version = version.split("-")[0]  # fabric-0.19.3-1.20.1
    modpack = data.get("installedModpack") or {}
    return Instance(
        folder=folder,
        name=data.get("name") or os.path.basename(folder),
        minecraft=minecraft,
        loader=loader,
        loader_version=version,
        memory=int(data.get("allocatedMemory") or 0) if data.get("isMemoryOverride") else 0,
        playtime=(data.get("timePlayed") or 0) / 3_600_000,  # milliseconds
        lastplayed=_timestamp(data.get("lastPlayed")),
        picture=data.get("profileImagePath") or modpack.get("thumbnailUrl") or "",
    )


def _read_prism(folder: str):
    with open(os.path.join(folder, "mmc-pack.json"), encoding="utf-8") as json_file:
        components = {c["uid"]: c.get("version", "") for c in json.load(json_file)["components"]}
    config = configparser.ConfigParser(interpolation=None, strict=False)
    with open(os.path.join(folder, "instance.cfg"), encoding="utf-8") as cfg_file:
        text = cfg_file.read()
    config.read_string(text if text.lstrip().startswith("[") else "[General]\n" + text)
    loader = next((name for name, uid in LOADERS.items() if uid in components), "")
    return Instance(
        folder=folder,
        name=config.get("General", "name", fallback=os.path.basename(folder)),
        minecraft=components.get("net.minecraft", ""),
        loader=loader,
        loader_version=components.get(LOADERS.get(loader, ""), ""),
        kind="prism",
    )


# Prism Launcher


def prism_data_dir() -> str:
    """Prism's own default folder, so an existing login is used. The home path is used
    directly, because XDG variables point elsewhere when running from the source tree."""
    return os.path.expanduser("~/.local/share/PrismLauncher")


def downloaded_prism() -> str:
    return os.path.join(settings.DATA_DIR, "prism", "PrismLauncher.AppImage")


def find_prism() -> str:
    """Path of an installed Prism Launcher, or an empty string."""
    system_prism = shutil.which("prismlauncher")
    if system_prism:
        return system_prism
    return downloaded_prism() if os.access(downloaded_prism(), os.X_OK) else ""


def install_prism(progress=None) -> str:
    """Downloads the official AppImage of the latest release and checks it.
    progress(done, total) is told the number of bytes; raising from it cancels."""
    release = http.Request(RELEASE_API).get().json
    name = "PrismLauncher-Linux-%s.AppImage" % os.uname().machine
    asset = next((a for a in release["assets"] if a["name"] == name), None)
    if not asset:
        raise RuntimeError("Prism Launcher has no download called %s" % name)
    algorithm, _sep, expected = (asset.get("digest") or "").partition(":")
    if algorithm != "sha256":
        raise RuntimeError("The download of %s has no checksum to verify" % name)

    target = downloaded_prism()
    part = target + ".part"
    os.makedirs(os.path.dirname(target), exist_ok=True)
    try:
        digest = hashlib.sha256()
        done = 0
        with urllib.request.urlopen(asset["browser_download_url"], timeout=60) as response, open(part, "wb") as out:
            total = int(response.headers.get("Content-Length") or asset.get("size") or 0)
            for block in iter(lambda: response.read(1 << 18), b""):
                out.write(block)
                digest.update(block)
                done += len(block)
                if progress:
                    progress(done, total)
        if digest.hexdigest() != expected:
            raise RuntimeError("The downloaded Prism Launcher is damaged (checksum mismatch)")
        os.chmod(part, 0o755)
        os.replace(part, target)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return target


def _memory_for(instance: Instance) -> int:
    if instance.memory:
        return instance.memory
    if not instance.loader:
        return 0
    total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // (1024 * 1024)
    return min(6144, total // 2)  # mod packs run out of memory with less


def _pack(instance: Instance) -> dict:
    components = [{"uid": "net.minecraft", "version": instance.minecraft, "important": True}]
    if instance.loader in ("fabric", "quilt"):
        components.append({"uid": "net.fabricmc.intermediary", "version": instance.minecraft})
    if instance.loader:
        components.append({"uid": LOADERS[instance.loader], "version": instance.loader_version})
    return {"components": components, "formatVersion": 1}


def prepare(instance: Instance, data_dir: str = "") -> str:
    """Makes sure Prism knows the instance and returns Prism's ID for it."""
    instances_dir = os.path.join(data_dir or prism_data_dir(), "instances")
    if instance.kind == "prism":
        if os.path.realpath(os.path.dirname(instance.folder)) == os.path.realpath(instances_dir):
            return os.path.basename(instance.folder)

    instance_id = "straycat-%s" % instance.appid
    target = os.path.join(instances_dir, instance_id)
    os.makedirs(instances_dir, exist_ok=True)
    if instance.kind == "prism":  # kept by another launcher of the same family
        if not os.path.islink(target):
            os.symlink(instance.folder, target)
        return instance_id

    os.makedirs(target, exist_ok=True)
    link = os.path.join(target, "minecraft")
    if not os.path.islink(link):
        os.symlink(instance.folder, link)

    # Rewritten every time: the other launcher may have updated the mod pack
    with open(os.path.join(target, "mmc-pack.json"), "w", encoding="utf-8") as json_file:
        json.dump(_pack(instance), json_file, indent=4)

    # Written once: afterwards the settings are the user's, edited in Prism
    config_path = os.path.join(target, "instance.cfg")
    if not os.path.exists(config_path):
        lines = ["[General]", "ConfigVersion=1.2", "InstanceType=OneSix", "name=%s" % instance.name]
        memory = _memory_for(instance)
        if memory:
            lines += ["OverrideMemory=true", "MinMemAlloc=512", "MaxMemAlloc=%d" % memory]
        with open(config_path, "w", encoding="utf-8") as cfg_file:
            cfg_file.write("\n".join(lines) + "\n")
    return instance_id
