import { randomUUID } from 'node:crypto';
import { expect, test } from '@playwright/test';
import { publicEnv, readRootEnv } from '../root-env';

test('profile menu and returning to study sections reuse session summaries', async ({ page, request, isMobile }, testInfo) => {
  test.setTimeout(90_000);
  const root = readRootEnv();
  const env = publicEnv(root);
  const authUrl = env.NEXT_PUBLIC_SUPABASE_URL;
  const apiUrl = env.NEXT_PUBLIC_API_URL;
  const adminKey = process.env.SUPABASE_STORAGE_KEY ?? root.SUPABASE_STORAGE_KEY;
  if (!authUrl || !apiUrl || !adminKey || !/^http:\/\/127\.0\.0\.1:\d+$/.test(authUrl)
    || !/^http:\/\/127\.0\.0\.1:\d+$/.test(apiUrl)) throw new Error('This test requires disposable loopback services.');
  const email = `profile-${randomUUID()}@example.com`;
  const password = `Local-${randomUUID()}`;
  const headers = { apikey: adminKey, ...(adminKey.startsWith('eyJ') ? { Authorization: `Bearer ${adminKey}` } : {}) };
  const created = await request.post(`${authUrl}/auth/v1/admin/users`, { headers,
    data: { email, password, email_confirm: true, user_metadata: { full_name: 'Profile Student', avatar_url: 'https://profile.example/photo.png' } } });
  expect(created.ok()).toBeTruthy();
  const user = await created.json();
  const counts = new Map<string, number>();
  const folder = { id: '10000000-0000-4000-8000-000000000001', title: 'Sample folder', description: '',
    status: 'active', parent_id: null, trashed_at: null, created_at: '2027-01-01T00:00:00Z', updated_at: '2027-01-01T00:00:00Z' };
  const note = { id: '10000000-0000-4000-8000-000000000002', title: 'Sample note', revision: 1,
    updated_at: folder.updated_at, citations: [], document: { type: 'doc', content: [
      { type: 'paragraph', content: [{ type: 'text', text: 'A note loaded on demand.' }] },
    ] } };
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  try {
    await page.route('https://profile.example/photo.png', (route) => route.fulfill({ contentType: 'image/png',
      body: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jY1kAAAAASUVORK5CYII=', 'base64') }));
    await page.route(`${apiUrl}/**`, async (route) => {
      const url = new URL(route.request().url());
      const path = url.pathname + url.search;
      counts.set(path, (counts.get(path) ?? 0) + 1);
      const body = url.pathname.endsWith('/billing/status') ? { configured: false, active: false, status: 'none',
        environment: 'test_mode', model: 'gpt-6.1-terra', daily_request_limit: 100, daily_output_token_limit: 100000,
        requests_today: 0, access_mode: 'byok', can_manage: false, price: null }
        : url.pathname.endsWith('/study-plan') ? null
        : url.pathname.endsWith('/folders') ? [folder]
        : url.pathname === `/v1/courses/${folder.id}` ? folder
        : url.pathname.endsWith(`/notes/${note.id}`) ? note
        : url.pathname.endsWith('/learning/notes') ? [note]
        : url.pathname.endsWith('/connections') ? { catalog: [], connections: [], default_provider: null }
        : url.pathname.endsWith('/limits') ? { max_upload_bytes: 26214400, allowed_extensions: ['txt'] } : [];
      await new Promise((resolve) => setTimeout(resolve, 150));
      await route.fulfill({ json: body, headers: { 'Access-Control-Allow-Origin': '*',
        'Access-Control-Allow-Headers': 'Authorization,Content-Type' } });
    });
    await page.goto('/sign-in');
    await page.getByLabel('Email', { exact: true }).fill(email);
    await page.getByLabel('Password', { exact: true }).fill(password);
    await page.getByRole('button', { name: 'Sign in with email' }).click();
    await expect(page.getByRole('heading', { name: 'Study workspace' })).toBeVisible();
    await page.getByLabel('Open account menu').click();
    await expect(page.locator('.account-popover')).toContainText('Profile Student');
    await expect(page.locator('.account-popover')).toContainText(email);
    await expect(page.locator('.account-popover .avatar img')).toBeVisible();
    await page.getByRole('link', { name: 'Account settings', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Settings', exact: true })).toBeVisible();
    await expect(page.locator('.settings-card').filter({ has: page.getByRole('heading', { name: 'Account', exact: true }) })).toContainText('Profile Student');
    expect(counts.get('/v1/me') ?? 0).toBe(0);

    async function studyTools() {
      if (isMobile) await page.getByLabel('Workspace menu', { exact: true }).click();
      await page.getByRole('navigation', { name: 'Workspace', exact: true }).filter({ visible: true })
        .getByRole('link', { name: 'Study Tools', exact: true }).click();
      await expect(page.getByRole('heading', { name: 'Study tools', exact: true })).toBeVisible();
    }
    await studyTools();
    await page.getByRole('link', { name: 'Notes', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Notes', exact: true })).toBeVisible();
    await expect(page.getByText('Study activity will appear here as you work.')).toBeVisible();
    const noteRequests = counts.get('/v1/library/activity?kind=note');
    const folderRequests = counts.get('/v1/folders');
    await studyTools();
    await page.getByRole('link', { name: 'Flashcards', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Flashcards', exact: true })).toBeVisible();
    await expect(page.getByText('Study activity will appear here as you work.')).toBeVisible();
    await studyTools();
    await page.getByRole('link', { name: 'Notes', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Notes', exact: true })).toBeVisible();
    await expect(page.getByText('Study activity will appear here as you work.')).toBeVisible();
    expect(counts.get('/v1/library/activity?kind=note')).toBe(noteRequests);
    expect(counts.get('/v1/folders')).toBe(folderRequests);
    // A fresh account returns JSON null, which is loaded data, not a loading state.
    await studyTools();
    await page.getByRole('link', { name: 'Study Progress', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Study plan', exact: true })).toBeVisible();
    await page.getByText('Create an exam plan', { exact: true }).click();
    await expect(page.getByLabel('Start date', { exact: true })).toBeVisible();
    await studyTools();
    await page.getByRole('link', { name: 'Notes', exact: true }).click();
    await page.getByRole('link', { name: 'Sample folder', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Notebook', exact: true })).toBeVisible();
    await page.getByRole('button', { name: /Sample note/ }).click();
    await expect(page.getByRole('textbox', { name: 'Note content', exact: true })).toContainText('A note loaded on demand.');
    await studyTools();
    await page.getByRole('link', { name: 'Flashcards', exact: true }).click();
    await page.getByRole('link', { name: 'Sample folder', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Flashcard decks', exact: true })).toBeVisible();
    expect(counts.get(`/v1/courses/${folder.id}/learning/quizzes`) ?? 0).toBe(0);
    expect(counts.get(`/v1/courses/${folder.id}/learning/attempts`) ?? 0).toBe(0);
    expect(await page.locator('body').evaluate((body) => body.scrollWidth <= innerWidth)).toBeTruthy();
    await page.getByLabel('Open account menu').click();
    await page.screenshot({ path: testInfo.outputPath('profile-menu.png') });
    await page.locator('.account-popover').getByRole('button', { name: 'Sign out', exact: true }).click();
    await expect(page).toHaveURL(/\/sign-in$/);
    expect(errors).toEqual([]);
  } finally {
    await request.delete(`${authUrl}/auth/v1/admin/users/${user.id}`, { headers });
  }
});
