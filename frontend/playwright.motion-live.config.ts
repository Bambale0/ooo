import { defineConfig, devices } from "@playwright/test";

const baseURL = process.env.MOTION_LIVE_ORIGIN;
if (baseURL !== "https://api.xn--e1aikcel5c5a.online") {
  throw new Error("MOTION_LIVE_ORIGIN must be the canonical public API site");
}
export default defineConfig({
  testDir: "./theme-tests",
  testMatch: "motion.spec.ts",
  workers: 1,
  timeout: 60000,
  use: {
    ...devices["Desktop Chrome"],
    baseURL,
    reducedMotion: "no-preference",
  },
});
