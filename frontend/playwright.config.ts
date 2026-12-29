import { defineConfig } from '@playwright/test';

/** Runs against a complete, running VisionForge. See CONTRIBUTING.md. */
export default defineConfig({
  testDir: 'tests',
  timeout: 600_000,
  expect: { timeout: 15_000 },
  workers: 1,
  forbidOnly: !!process.env.CI,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: process.env.E2E_URL ?? 'http://localhost:5173',
    ignoreHTTPSErrors: true,
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: process.env.E2E_SHOTS ? 2 : 1,
    trace: process.env.CI ? 'retain-on-failure' : 'off',
    screenshot: 'only-on-failure',
  },
});
