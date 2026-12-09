import { existsSync, readFileSync } from "node:fs";
import { parseEnv } from "node:util";
import { fileURLToPath, URL } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import tailwindcss from "@tailwindcss/vite";

const rootEnv = new URL("../.env", import.meta.url);
const neonEnv = existsSync(rootEnv) ? rootEnv : new URL("../.env.local", import.meta.url);
const neonAuthUrl = process.env.NEON_AUTH_BASE_URL ??
  (existsSync(neonEnv) ? parseEnv(readFileSync(neonEnv, "utf8")).NEON_AUTH_BASE_URL : undefined);

export default defineConfig({
  plugins: [react(), tailwindcss()],
  define: {
    "import.meta.env.VITE_NEON_AUTH_URL": JSON.stringify(neonAuthUrl ?? ""),
  },
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
});
