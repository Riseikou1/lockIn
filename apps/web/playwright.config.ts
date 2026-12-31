import { existsSync } from 'node:fs';
import { loadEnvFile } from 'node:process';
import { defineConfig, devices } from '@playwright/test';

for (const file of ['.env.local']) {
  if (existsSync(file)) loadEnvFile(file);
}
const baseURL = process.env.NEXT_PUBLIC_SITE_URL ?? 'http://127.0.0.1:3000';

export default defineConfig({
  testDir: './tests',
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  reporter: 'list',
  use: { baseURL, trace: 'off', launchOptions: { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE } },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'] } },
    { name: 'mobile', use: { ...devices['Pixel 7'] } },
  ],
  webServer: {
    command: 'npm run start', url: baseURL, reuseExistingServer: !process.env.CI, timeout: 60_000,
    env: Object.fromEntries(Object.entries(process.env).filter(([name, value]) => Boolean(value) && name.startsWith('NEXT_PUBLIC_'))) as Record<string, string>,
  },
});
