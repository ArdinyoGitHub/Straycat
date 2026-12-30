# Changelog

Straycat's own versions. The Lutris version it is based on is separate.

## 0.7.1 - 2026-12-30

- The Lutris links in the menu are grouped under a "Lutris" submenu, which also
  holds the credits and license window.
- "About Straycat" opens the project page.
- New tagline: "Game launcher for every game you own".

## 0.7.0 - 2026-12-29

- A "Wine versions" window (menu, or the Wine runner's versions button) installs
  and removes Proton-GE, Proton-CachyOS, Wine-GE and Wine builds. Valve's Proton
  is installed through Steam.
- A download manager button lists everything being downloaded.
- A filter button hides platforms, shows hidden games, or shows only favourites
  or installed games.
- The menu button is gone: click the Straycat logo instead.

## 0.6.1 - 2026-12-28

- If a Windows or Linux game's executable is a .desktop shortcut, saving the game
  replaces it with the program the shortcut starts, along with its arguments,
  working directory and Wine prefix.

## 0.6.0 - 2026-12-27

- A Minecraft source (enable it in Preferences > Sources) lists the CurseForge,
  Prism Launcher and MultiMC instances found in "instances" folders on the computer
  and plays them through Prism Launcher, which it can download if it is missing.
  Instance folders are linked, not copied.
- Runners are listed under Sources, both in the sidebar and in the preferences.
- "Export library" saves a .zip file where you choose; import it again from
  "Scan a folder for games".
- Games installed through the Epic Games Store client are detected again.
- An optional MCP server in `mcp/`, based on lutris-mcp (MIT), lets AI assistants
  browse and manage the library.

## 0.5.1 - 2026-12-27

- First downloadable build: an x86_64 AppImage.
- The about dialog and remaining window icons show Straycat instead of Lutris.

## 0.5.0 - 2026-12-27

- Drop .exe files on the main window to add them as Windows games, with the name and
  executable already filled in.
- Adding a game by hand asks for the Wine prefix only once, on the first tab.

## 0.4.0 - 2026-12-26

- The Sources and Runners sections of the sidebar end with an Add entry, which opens
  the preferences on that page.

## 0.3.1 - 2026-12-26

- Console mode reads button positions from the SDL controller database. On pads such
  as the Logitech F710 in DirectInput mode, buttons did the wrong things.

## 0.3.0 - 2026-12-26

- Console mode uses Steam's wide library art as the background of Steam games, when
  the Steam client has it cached.
- Console mode shows the game's icon after its name.

## 0.2.0 - 2026-12-26

- Games without cover art show the Straycat logo instead of a grey tile. Its colour
  comes from the first word of the game's name, so a series shares one colour.

## 0.1.1 - 2026-12-26

- Console mode draws on the GPU: a 1080p frame takes about 4 ms instead of 68 ms.
- Console mode no longer freezes for a moment every two seconds while looking for gamepads.
- The carousel animates in step with the screen.

## 0.1.0 - 2026-12-26

- First version: folder scan, portable library file, prefix choice, import from
  Lutris and Heroic, console mode.
