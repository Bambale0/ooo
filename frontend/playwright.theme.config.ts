import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./theme-tests",
  fullyParallel: true,
  workers: 2,
  use: {
    baseURL: "http://127.0.0.1:4174",
    ...devices["Desktop Chrome"],
    reducedMotion: "reduce",
  },
  webServer: {
    command: "python3 tests/serve_theme.py",
    url: "http://127.0.0.1:4174/home.html",
    reuseExistingServer: false,
  },
});
