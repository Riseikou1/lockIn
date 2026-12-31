import { randomUUID } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { parseEnv } from 'node:util';
import { expect, test, type Page } from '@playwright/test';

async function login(page: Page, email: string, password: string) {
  await page.getByLabel('Email', { exact: true }).fill(email);
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign in with email' }).click();
  await expect(page.getByRole('heading', { name: 'Study overview' })).toBeVisible();
}

test('student persists, downloads and manages private course materials', async ({ page, request }) => {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const apiEnv = await readFile('../api/.env', 'utf8').catch(() => '');
  const adminKey = process.env.SUPABASE_STORAGE_KEY ?? parseEnv(apiEnv).SUPABASE_STORAGE_KEY;
  const publicKey = process.env.NEXT_PUBLIC_SUPABASE_KEY;
  const api = process.env.NEXT_PUBLIC_API_URL;
  if (!url || !adminKey || !publicKey || !api || !/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(url)) {
    throw new Error('Browser tests require the local web/API environment files and a disposable Supabase stack.');
  }
  const email = `browser-${randomUUID()}@example.com`;
  const password = `Local-${randomUUID()}`;
  const admin = { apikey: adminKey, ...(adminKey.startsWith('eyJ') ? { Authorization: `Bearer ${adminKey}` } : {}) };
  const setup = await request.post(`${url}/auth/v1/admin/users`, { headers: admin, data: { email, password, email_confirm: true } });
  expect(setup.ok()).toBeTruthy();
  const user = await setup.json() as { id: string };
  try {
    await page.goto('/');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(/more room.*to learn/i);
    await page.goto('/workspace');
    await expect(page).toHaveURL(/\/sign-in$/);
    await login(page, email, password);
    await page.getByRole('button', { name: 'New course' }).first().click();
    await page.getByLabel('Course title').fill('Landscape Ecology');
    await page.getByLabel('Description').fill('Readings and field observations');
    await page.getByRole('button', { name: 'Create course' }).click();
    await expect(page.getByRole('heading', { name: 'Landscape Ecology' })).toBeVisible();
    const picker = page.getByTestId('material-picker');
    await picker.setInputFiles({ name: 'fake.pdf', mimeType: 'application/pdf', buffer: Buffer.from('This is not a PDF.') });
    await expect(page.getByRole('list', { name: 'Upload progress' }).getByRole('alert')).toContainText('does not match its extension');
    await page.getByRole('button', { name: 'Dismiss upload message for fake.pdf' }).click();
    const content = '# Week 1\nRead Chapter Two.\n';
    await picker.setInputFiles([
      { name: 'lecture.md', mimeType: 'text/markdown', buffer: Buffer.from(content) },
      { name: 'reading.txt', mimeType: 'text/plain', buffer: Buffer.from('Read pages 1 to 4.') },
    ]);
    const materials = page.getByRole('list', { name: 'Course materials' });
    await expect(materials.getByRole('listitem')).toHaveCount(2);
    expect(await page.locator('body').evaluate((body) => body.scrollWidth <= window.innerWidth)).toBeTruthy();
    await page.reload();
    await expect(materials.getByRole('listitem')).toHaveCount(2);
    await page.getByRole('button', { name: 'Rename lecture.md' }).click();
    await page.getByLabel('Filename').fill('Week one.md');
    await page.getByRole('button', { name: 'Save name' }).click();
    await expect(materials.getByText('Week one.md')).toBeVisible();
    const downloadReady = page.waitForEvent('download');
    await page.getByRole('button', { name: 'Download Week one.md' }).click();
    const download = await downloadReady;
    expect(download.suggestedFilename()).toBe('Week one.md');
    expect(await readFile((await download.path())!, 'utf8')).toBe(content);
    await page.getByRole('button', { name: 'Delete reading.txt' }).click();
    await page.getByRole('button', { name: 'Confirm deletion' }).click();
    await expect(materials.getByRole('listitem')).toHaveCount(1);
    await page.getByRole('navigation', { name: 'Workspace' }).getByRole('link', { name: 'Settings' }).click();
    await page.getByRole('radio', { name: 'Dark' }).check();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
    await page.getByRole('button', { name: 'Sign out' }).click();
    await expect(page).toHaveURL(/\/sign-in$/);
    await page.goto('/workspace/courses');
    await expect(page).toHaveURL(/\/sign-in$/);
    await login(page, email, password);
    await page.getByRole('link', { name: /Landscape Ecology/ }).click();
    await expect(materials.getByText('Week one.md')).toBeVisible();
    await page.getByRole('button', { name: 'Delete course' }).click();
    await page.getByRole('button', { name: 'Confirm deletion' }).click();
    await expect(page.getByRole('heading', { name: 'No courses yet' })).toBeVisible();
  } finally {
    const tokenResponse = await request.post(`${url}/auth/v1/token?grant_type=password`, { headers: { apikey: publicKey }, data: { email, password } });
    expect(tokenResponse.ok()).toBeTruthy();
    const token = (await tokenResponse.json()).access_token as string;
    const headers = { Authorization: `Bearer ${token}` };
    const list = await request.get(`${api}/v1/courses`, { headers });
    for (const course of await list.json()) {
      const deletion = await request.delete(`${api}/v1/courses/${course.id}`, { headers });
      expect(deletion.status()).toBe(204);
    }
    const removed = await request.delete(`${url}/auth/v1/admin/users/${user.id}`, { headers: admin });
    expect(removed.ok()).toBeTruthy();
  }
});
