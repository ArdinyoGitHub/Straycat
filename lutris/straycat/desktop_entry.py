"""Turns a .desktop file given as a game's executable into what it starts."""

import os
import re
import shlex
import shutil
from gettext import gettext as _
from urllib.parse import unquote, urlparse

from gi.repository import GLib

GROUP = "Desktop Entry"
ASSIGNMENT = re.compile(r"^[A-Za-z_]\w*=")


def _value(entry, key):
    try:
        return entry.get_string(GROUP, key)
    except GLib.Error:
        try:
            return entry.get_value(GROUP, key)  # a lone backslash is not a valid escape
        except GLib.Error:
            return ""


def read(path):
    """Returns (command words, working directory) of a .desktop file."""
    entry = GLib.KeyFile()
    try:
        entry.load_from_file(path, GLib.KeyFileFlags.NONE)
    except GLib.Error as ex:
        raise ValueError(_("%s cannot be read: %s") % (path, ex.message)) from ex

    working_dir = _value(entry, "Path")
    url = _value(entry, "URL")
    if _value(entry, "Type") == "Link" and url:
        parsed = urlparse(url)
        return [unquote(parsed.path) if parsed.scheme == "file" else url], working_dir

    try:
        words = shlex.split(_value(entry, "Exec"))
    except ValueError as ex:
        raise ValueError(_("The command in %s cannot be understood.") % path) from ex
    # %f, %U and the like stand for files the desktop would pass in
    words = [word.replace("%%", "%") for word in words if not re.fullmatch("%[a-zA-Z]", word)]
    if not words:
        raise ValueError(_("%s does not say what to run.") % path)
    return words, working_dir


def _split_env(words):
    """Separates a leading "env A=b" from the command."""
    env = {}
    if words and os.path.basename(words[0]) == "env":
        words = words[1:]
    while words and ASSIGNMENT.match(words[0]):
        name, value = words[0].split("=", 1)
        env[name] = value
        words = words[1:]
    return env, words


def _unix_path(windows_path, prefix):
    drive, rest = windows_path[0].lower(), windows_path[2:].replace("\\", "/").lstrip("/")
    root = os.path.join(prefix, "dosdevices", drive + ":")
    if not os.path.exists(root) and drive == "c":
        root = os.path.join(prefix, "drive_c")
    return os.path.normpath(os.path.join(os.path.realpath(root), rest))


def resolve(path, runner_name, prefix=""):
    """Returns the game options that replace a .desktop executable."""
    seen = set()
    path = os.path.expanduser(path)
    words, working_dir, env = [path], "", {}
    # A .desktop may point at another one
    while words[0].lower().endswith(".desktop"):
        path = os.path.realpath(words[0])
        if path in seen or not os.path.isfile(path):
            raise ValueError(_("%s does not lead to a program.") % words[0])
        seen.add(path)
        words, entry_dir = read(path)
        working_dir = entry_dir or working_dir
        new_env, words = _split_env(words)
        env.update(new_env)
        if not words:
            raise ValueError(_("%s does not say what to run.") % path)

    base_dir = os.path.expanduser(working_dir) or os.path.dirname(path)
    options = {}
    if runner_name == "wine":
        program = os.path.basename(words[0]).lower()
        if program in ("wine", "wine64"):
            words = words[1:]
        if words and words[0].lower() in ("start", "start.exe"):
            words = words[1:]
            while words and words[0].lower() in ("/unix", "/b", "/wait"):
                words = words[1:]
        if not words:
            raise ValueError(_("%s does not say what to run.") % path)
        target = words[0]
        prefix = env.get("WINEPREFIX") or prefix
        if re.match(r"^[A-Za-z]:[\\/]", target):
            prefix = os.path.expanduser(prefix or "~/.wine")
            target = _unix_path(target, prefix)
            options["prefix"] = prefix
        elif env.get("WINEPREFIX"):
            options["prefix"] = prefix
        target = os.path.join(base_dir, os.path.expanduser(target))
        if not target.lower().endswith((".exe", ".lnk", ".bat", ".msi")):
            raise ValueError(_("This shortcut starts a Linux program. Choose the Linux runner for it."))
        arguments = words[1:]
    else:
        if env:
            words = ["env"] + [f"{name}={value}" for name, value in env.items()] + words
        target = os.path.expanduser(words[0])
        if not os.path.isabs(target):
            local = os.path.join(base_dir, target)
            target = local if os.path.isfile(local) else shutil.which(target) or local
        arguments = words[1:]

    if not os.path.isfile(target):
        raise ValueError(_("The shortcut points to %s, which does not exist.") % target)
    options["exe"] = target
    if arguments:
        options["args"] = shlex.join(arguments)
    if working_dir:
        options["working_dir"] = os.path.expanduser(working_dir)
    return options


def follow(game_config, runner_name):
    """Returns the changes to a game's options if its executable is a .desktop file, else {}."""
    exe = (game_config.get("exe") or "").strip()
    if runner_name not in ("wine", "linux") or not exe.lower().endswith(".desktop"):
        return {}
    options = resolve(exe, runner_name, game_config.get("prefix") or "")
    # Arguments typed by the user go after the shortcut's own
    if options.get("args") and game_config.get("args"):
        options["args"] += " " + game_config["args"]
    return options
