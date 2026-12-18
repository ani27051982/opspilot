// Author: Animesh Kumar Dubey
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    setupFiles: "./src/test-setup.ts",
    coverage: {
      provider: "v8",
      include: ["src/**/*.{ts,tsx}"],
      // main.tsx only mounts <App /> into the page; test-setup.ts and vite-env.d.ts are test and type support.
      exclude: ["src/main.tsx", "src/test-setup.ts", "src/vite-env.d.ts", "src/**/*.test.{ts,tsx}"],
      reporter: ["text", "lcov"],
      reportsDirectory: "coverage",
      thresholds: { lines: 90 },
    },
  },
});
