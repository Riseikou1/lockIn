import { defineConfig, devices } from '@playwright/test';
import { publicEnv } from './root-env';

const webEnv = publicEnv();
const baseURL = webEnv.NEXT_PUBLIC_SITE_URL ?? 'http://127.0.0.1:3000';

export default defineConfig({
  testDir: './tests',
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  reporter: 'list',
  use: { baseURL, trace: 'off', screenshot: 'only-on-failure', actionTimeout: 12_000, launchOptions: { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE } },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'] } },
    { name: 'mobile', use: { ...devices['Pixel 7'] } },
  ],
  webServer: {
    command: 'npm run start', url: baseURL, reuseExistingServer: !process.env.CI, timeout: 60_000,
    env: webEnv,
  },
});
