import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    pool: "forks",
    restoreMocks: true,
    env: { STRAYCAT_BIN: "lutris" },
    exclude: ["dist/**", "node_modules/**"],
  },
});
