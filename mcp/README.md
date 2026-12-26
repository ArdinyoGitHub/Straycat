# Straycat MCP server

Lets an AI assistant browse and manage your Straycat library.

Based on [lutris-mcp](https://github.com/Praeses0/lutris-mcp) by Praeses0, commit
`e79eb4f`, under the MIT License in [LICENSE](LICENSE). Straycat itself is GPL-3.0.

Changes from the original: Straycat's data and config folders and launcher, shell
quoting for game names and paths passed to `pgrep`, and the database journal mode
is left as it is.
better-sqlite3 is updated to 12 so that it builds on current Node.

## Setup

Needs Node.js 20 or newer.

```sh
cd mcp
npm ci
npm run build
```

Then register `node /path/to/Straycat/mcp/dist/index.js` as a stdio MCP server in
your assistant. If you use the AppImage, set `STRAYCAT_BIN` to its path.

Straycat writes no log files, so `view_game_log` finds nothing.

Several tools change or delete library entries and game configs, and can run
installers. Allow only what you are comfortable with.
