/// <reference types="vitest" />
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// The build is stamped by deploy/build-frontend.sh (APP_VERSION env).
// The client compares it with /api/state's app_version and reloads itself
// when they differ, so an installed PWA resumed without navigation still
// picks up new code.
const appVersion = process.env.APP_VERSION || "dev";

export default defineConfig({
  plugins: [react()],
  define: {
    __APP_VERSION__: JSON.stringify(appVersion),
  },
  build: {
    // deploy/build-frontend.sh overrides outDir to a staging directory and
    // swaps it into ../public only after a successful build.
    outDir: "../public",
    emptyOutDir: true,
    sourcemap: false,
  },
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8317",
      "/healthz": "http://127.0.0.1:8317",
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
