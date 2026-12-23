// Author: Animesh Kumar Dubey
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  // Fonts stay files of their own: the content security policy allows no data: addresses for them.
  build: { assetsInlineLimit: 0 },
  // Port 3000 matches the redirect URI registered in the local Keycloak realm. For work on the console,
  // stop the gateway container, publish the API on 8080 and run "npm run dev".
  server: { port: 3000, strictPort: true, proxy: { "/api": "http://localhost:8080" } },
  preview: { port: 3000, strictPort: true },
  test: {
    include: ["src/**/*.test.tsx"],
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
    coverage: {
      provider: "v8",
      include: ["src/**/*.{ts,tsx}"],
      // Everything that ships counts; only the tests themselves are left out.
      exclude: ["src/**/*.test.tsx", "src/test-*"],
      reporter: ["text", "lcov"],
      thresholds: { lines: 99, branches: 99, functions: 99, statements: 99 },
    },
  },
});
