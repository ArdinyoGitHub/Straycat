import { existsSync } from "fs";
import { homedir } from "os";
import path from "path";
import { fileURLToPath } from "url";

// Same locations as lutris/settings.py in Straycat.
export function getDataDir(): string {
  return (
    process.env.LUTRIS_DATA_DIR ||
    path.join(process.env.XDG_DATA_HOME || path.join(homedir(), ".local", "share"), "straycat")
  );
}

export function getConfigDir(): string {
  if (process.env.LUTRIS_GAMES_CONFIG_DIR) return process.env.LUTRIS_GAMES_CONFIG_DIR;
  const config = path.join(
    process.env.XDG_CONFIG_HOME || path.join(homedir(), ".config"),
    "straycat"
  );
  return path.join(existsSync(config) ? config : getDataDir(), "games");
}

// The launcher this server ships next to. Set STRAYCAT_BIN to use an AppImage.
export function getLauncher(): string {
  return (
    process.env.STRAYCAT_BIN ||
    path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../bin/lutris")
  );
}
