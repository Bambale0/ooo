import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  fullyParallel: true,
  use: { baseURL: "http://127.0.0.1:4173", ...devices["Desktop Chrome"] },
  webServer: {
    command: "python3 tests/serve_export.py",
    url: "http://127.0.0.1:4173/cabinet-ui/",
    reuseExistingServer: false,
  },
});
