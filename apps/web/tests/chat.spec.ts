import { randomUUID } from 'node:crypto';
import { expect, test } from '@playwright/test';
import { publicEnv, readRootEnv } from '../root-env';

test('student connects a provider and streams, resumes, and manages study chats', async ({ page, request, isMobile }, info) => {
  test.setTimeout(100_000);
  const env = readRootEnv();
  const web = publicEnv(env);
  const supabase = web.NEXT_PUBLIC_SUPABASE_URL;
  const publicKey = web.NEXT_PUBLIC_SUPABASE_KEY;
  const api = web.NEXT_PUBLIC_API_URL;
  const storage = process.env.SUPABASE_STORAGE_KEY ?? env.SUPABASE_STORAGE_KEY;
  if (!supabase || !/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(supabase) || !storage || !api || !publicKey) {
    throw new Error('The chat browser test requires a disposable local Supabase stack.');
  }
  const email = `m5-chat-${randomUUID()}@example.com`;
  const password = `Local-${randomUUID()}`;
  const admin = { apikey: storage, ...(storage.startsWith('eyJ') ? { Authorization: `Bearer ${storage}` } : {}) };
  expect((await request.post(`${supabase}/auth/v1/admin/users`, {
    headers: admin, data: { email, password, email_confirm: true },
  })).ok()).toBeTruthy();
  const token = await request.post(`${supabase}/auth/v1/token?grant_type=password`, { headers: { apikey: publicKey }, data: { email, password } });
  const authorization = { Authorization: `Bearer ${(await token.json()).access_token}` };
  const params = { headers: authorization };
  const folder = await request.post(`${api}/v1/folders`, { ...params, data: { title: 'Biology seminar' } });
  expect(folder.ok()).toBeTruthy();
  const { id } = await folder.json() as { id: string };
  let fileId = '';
  const key = 'synthetic-browser-key-3141';
  try {
    await page.goto('/');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(/Turn your study materials/);
    await page.screenshot({ path: info.outputPath('landing.png'), fullPage: true });
    await page.getByLabel('Interface language').selectOption('ko');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(/학습 자료를/);
    await page.getByLabel('화면 언어').selectOption('en');
    await page.getByLabel('Color theme', { exact: true }).first().click();
    await page.getByRole('radio', { name: 'Dark' }).check();
    await page.goto('/sign-in');
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
    await expect(page.getByRole('button', { name: 'Continue with Google' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Continue with Kakao' })).toBeVisible();
    await page.screenshot({ path: info.outputPath('sign-in.png'), fullPage: true });
    await page.getByLabel('Email', { exact: true }).fill(email);
    await page.getByLabel('Password', { exact: true }).fill(password);
    await page.getByRole('button', { name: 'Sign in with email' }).click();
    await expect(page).toHaveURL(/\/workspace$/);
    await page.goto('/workspace/chat');
    await expect(page.getByText('Connect an AI provider to send messages.')).toBeVisible();
    await page.getByRole('link', { name: 'Open AI settings' }).click();
    await page.getByRole('button', { name: 'About LockIn Pro' }).click();
    await expect(page.getByRole('dialog')).toContainText('Billing is not available yet');
    await expect(page.getByRole('dialog').getByRole('textbox')).toHaveCount(0);
    const closePro = page.getByRole('button', { name: 'Close', exact: true });
    if (isMobile) await closePro.tap();
    else await closePro.click();
    await page.getByLabel('API key', { exact: true }).fill(key);
    await page.getByRole('button', { name: 'Validate key', exact: true }).click();
    await expect(page.getByText('The provider accepted the key.')).toBeVisible();
    await page.getByRole('button', { name: 'Validate and save' }).click();
    await expect(page.getByText(/Connected · ••••3141/)).toBeVisible();
    await page.getByRole('radio', { name: 'Light' }).check();
    const outputLanguage = page.getByLabel('Default language for chat and generated study materials');
    await outputLanguage.selectOption('ko');
    await page.reload();
    await expect(outputLanguage).toHaveValue('ko');
    await expect(page.locator('html')).toHaveAttribute('lang', 'en');
    await outputLanguage.selectOption('en');
    await expect(page.getByText(/Connected · ••••3141/)).toBeVisible();
    expect(await page.evaluate((secret) => Object.values({ ...localStorage, ...sessionStorage }).join(' ').includes(secret), key)).toBeFalsy();
    await page.screenshot({ path: info.outputPath('settings.png'), fullPage: true });

    const file = await request.put(`${api}/v1/courses/${id}/files/uploads/${randomUUID()}`, {
      headers: { ...authorization, 'Content-Type': 'application/octet-stream', 'X-Filename': 'Cell respiration.md' },
      data: '# Energy\nA proton gradient powers ATP synthesis.',
    });
    expect(file.ok()).toBeTruthy();
    fileId = (await file.json()).id;
    expect((await request.post(`${api}/v1/courses/${id}/files/${fileId}/processing`, params)).ok()).toBeTruthy();
    await page.goto('/workspace/chat');
    await page.getByRole('textbox', { name: 'Message' }).fill('What is ATP?');
    await page.getByRole('button', { name: 'Send message' }).click();
    await expect(page.getByText('Here is a mock study answer.')).toBeVisible();
    await expect(page.locator('pre code.hljs')).toBeVisible();
    await page.getByRole('button', { name: 'Rename conversation' }).click();
    await page.getByLabel('Conversation name').fill('Biology recap');
    await page.getByRole('button', { name: 'Save name' }).click();
    await page.reload();
    await page.getByRole('button', { name: 'Biology recap' }).click();
    await expect(page.getByText('Here is a mock study answer.')).toBeVisible();
    await page.getByRole('button', { name: 'Regenerate' }).click();
    await expect(page.getByText('Here is a mock study answer.')).toHaveCount(2);
    await page.getByRole('textbox', { name: 'Message' }).fill('slow-test');
    await page.getByRole('button', { name: 'Send message' }).click();
    await expect(page.getByText('Working…')).toBeVisible();
    await page.getByRole('button', { name: 'Stop generation' }).click();
    await expect(page.getByText('Generation stopped.')).toBeVisible();

    await page.goto(`/workspace/courses/${id}?document=${fileId}`);
    const docChat = page.getByRole('region', { name: 'AI Chat', exact: true });
    if (isMobile) await page.getByRole('group', { name: 'Document panels' }).getByRole('button', { name: 'AI Chat' }).click();
    await docChat.getByRole('checkbox', { name: /Share selected study content/ }).check();
    await docChat.getByRole('textbox', { name: 'Message' }).fill('Explain the proton gradient');
    await docChat.getByRole('button', { name: 'Send message' }).click();
    await expect(docChat.getByRole('link', { name: /Cell respiration.md.*Section/ })).toBeVisible();
    await expect(docChat.locator('.katex').first()).toBeVisible();
    expect(await page.evaluate(() => document.body.scrollWidth <= window.innerWidth)).toBeTruthy();
    await page.screenshot({ path: info.outputPath('document-chat.png'), fullPage: true });

    await page.goto(`/workspace/courses/${id}?section=tutor`);
    await page.getByRole('checkbox', { name: /Share selected study content/ }).check();
    await page.getByRole('button', { name: 'Summarize entire folder' }).click();
    await expect(page.getByRole('heading', { name: 'Folder study guide' })).toBeVisible();
    await expect(page.getByText('File coverage (1/1)')).toBeVisible();
    await page.screenshot({ path: info.outputPath('folder-chat.png'), fullPage: true });

    await page.goto('/workspace/chat');
    await page.getByRole('button', { name: 'Attach study materials' }).click();
    await page.getByRole('dialog').getByRole('checkbox', { name: 'Cell respiration.md' }).check();
    await page.getByRole('dialog').getByRole('button', { name: 'Done' }).click();
    await page.getByRole('checkbox', { name: /Share selected study content/ }).check();
    await page.getByRole('textbox', { name: 'Message' }).fill('Explain the attachment');
    await page.getByRole('button', { name: 'Send message' }).click();
    await expect(page.getByRole('link', { name: /Cell respiration.md.*Section/ })).toBeVisible();
    await page.getByRole('button', { name: 'Delete conversation', exact: true }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Delete conversation', exact: true }).click();
    await expect(page.getByRole('button', { name: 'Explain the attachment', exact: true })).toHaveCount(0);
    await page.goto('/workspace/settings');
    await page.getByRole('button', { name: 'Remove key', exact: true }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Remove key' }).click();
    await expect(page.getByText(/Connected ·/)).toHaveCount(0);
  } finally {
    if (fileId) await request.delete(`${api}/v1/courses/${id}/files/${fileId}`, params);
    await request.delete(`${api}/v1/courses/${id}`, params);
  }
});

test('Google and Kakao sign-in use the configured Supabase callback', async ({ page }) => {
  const site = publicEnv().NEXT_PUBLIC_SITE_URL;
  for (const [button, provider, scope] of [
    ['Continue with Google', 'google', null],
    ['Continue with Kakao', 'custom:kakao', 'profile_nickname'],
  ] as const) {
    await page.goto('/sign-in');
    await page.route('**/auth/v1/authorize?**', async (route) => {
      const url = new URL(route.request().url());
      expect(url.searchParams.get('provider')).toBe(provider);
      expect(url.searchParams.get('redirect_to')).toBe(`${site}/auth/callback`);
      expect(url.searchParams.get('scopes')).toBe(scope);
      await route.fulfill({ status: 200, contentType: 'text/html', body: '<h1>OAuth request captured</h1>' });
    }, { times: 1 });
    await page.getByRole('button', { name: button }).click();
    await expect(page.getByRole('heading', { name: 'OAuth request captured' })).toBeVisible();
  }
});
