.. image:: share/icons/hicolor/scalable/apps/io.github.ArdinyoGitHub.Straycat.svg
   :width: 128
   :align: center
   :alt: Straycat logo

********
Straycat
********

Straycat is a Linux game launcher built for libraries that live outside the
stores: folders of Windows games on a separate drive that should survive a
system reinstall. Add them in bulk, restore them all in one go, and play them
from the desktop or from a fullscreen controller view.

Straycat is a fork of `Lutris <https://github.com/lutris/lutris>`_ (GPL-3.0) and
keeps its runners, installers and store integrations. It is an independent
project, not affiliated with or endorsed by the Lutris team.

**Status:** early development.

AI assistants
=============

An optional MCP server is in `mcp/ <mcp/README.md>`_. It is based on
`lutris-mcp <https://github.com/Praeses0/lutris-mcp>`_ by Praeses0 (MIT).

Download
========

Get the AppImage from the `latest release
<https://github.com/ArdinyoGitHub/Straycat/releases/latest>`_, then::

    chmod +x Straycat-*-x86_64.AppImage
    ./Straycat-*-x86_64.AppImage

It is for x86_64 and needs glibc 2.39 or newer (roughly 2024 distributions) and
FUSE. Wine and other runners are not bundled.

How it differs from Lutris
==========================

================  ==========================================================
Feature           What Straycat adds
================  ==========================================================
Folder scan       Point it at a folder, review the games it finds, rename
                  them and add them all at once.
Portable library  ``straycat-library.json`` and ``straycat-media/`` are saved
                  next to the games with relative paths: settings,
                  categories, covers and play time. After a reinstall, one
                  *Restore* brings everything back.
Prefix choice     When adding a Windows game, pick its own prefix (default),
                  a shared one, another game's, or any folder.
Import            Bring over games from an installed Lutris or Heroic.
Console mode      A fullscreen library view for gamepads, from the header
                  button or ``--console``.
Steam sync        Also adds installed games missing from your account's
                  library (such as Steam Family games) and works from disk
                  when Steam's servers cannot be reached.
Look              Near-black theme by default (a light theme can still be
                  chosen), Adwaita icons, its own name and icon.
Separate data     Uses its own ``straycat`` config, data and cache folders, so
                  it can be installed beside Lutris.
================  ==========================================================

Current limitations
===================

* Game saves are **not** part of the library file; they stay in the Wine prefix.
  Save backup is planned.
* The folder scanner's rules were tuned on one game collection. Check its
  suggestions before adding.
* Importing GOG, Epic and Amazon games from Heroic are still in test
though still available
* Much of the interface and documentation still says "Lutris".

Running from source
===================

Straycat needs the same dependencies as Lutris' GTK 4 development branch (see
``INSTALL.rst``). The easiest way to get them is to install your
distribution's Lutris package and check ``GTK4-KNOWN-ISSUES.md``. Then::

    git clone https://github.com/ArdinyoGitHub/Straycat.git
    cd Straycat
    ./bin/lutris

Console mode reads gamepads through ``python-evdev``.

License and credits
===================

GPL-3.0, see ``LICENSE``. Straycat is built on the work of the Lutris team and
contributors, listed in ``AUTHORS``.
