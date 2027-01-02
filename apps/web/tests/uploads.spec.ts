import { randomUUID } from 'node:crypto';
import { expect, test } from '@playwright/test';
import { publicEnv, readRootEnv } from '../root-env';

test('uploads a real file and removes a failed upload without a deletion dialog', async ({ page, request }) => {
  test.setTimeout(60_000);
  const root = readRootEnv();
  const env = publicEnv(root);
  const authUrl = env.NEXT_PUBLIC_SUPABASE_URL;
  const apiUrl = env.NEXT_PUBLIC_API_URL;
  const adminKey = process.env.SUPABASE_STORAGE_KEY ?? root.SUPABASE_STORAGE_KEY;
  if (!authUrl || !apiUrl || !adminKey || !/^http:\/\/127\.0\.0\.1:\d+$/.test(authUrl)
    || !/^http:\/\/127\.0\.0\.1:\d+$/.test(apiUrl)) throw new Error('Use disposable loopback services.');
  const email = `upload-${randomUUID()}@example.com`;
  const password = `Local-${randomUUID()}`;
  const admin = { apikey: adminKey, Authorization: `Bearer ${adminKey}` };
  const setup = await request.post(`${authUrl}/auth/v1/admin/users`, { headers: admin,
    data: { email, password, email_confirm: true } });
  expect(setup.ok()).toBeTruthy();
  const user = await setup.json();
  const session = await request.post(`${authUrl}/auth/v1/token?grant_type=password`, {
    headers: { apikey: env.NEXT_PUBLIC_SUPABASE_KEY! }, data: { email, password },
  });
  const auth = { Authorization: `Bearer ${(await session.json()).access_token}` };
  const created = await request.post(`${apiUrl}/v1/courses`, { headers: auth, data: { title: 'Upload check' } });
  expect(created.ok()).toBeTruthy();
  const folder = await created.json();
  try {
    await page.goto('/sign-in');
    await page.getByLabel('Email', { exact: true }).fill(email);
    await page.getByLabel('Password', { exact: true }).fill(password);
    await page.getByRole('button', { name: 'Sign in with email' }).click();
    await expect(page.getByRole('heading', { name: 'Study workspace' })).toBeVisible();
    await page.goto(`/workspace/courses/${folder.id}`);
    const picker = page.getByTestId('material-picker');
    const content = 'A real upload through FastAPI and Supabase Storage.\n';
    await picker.setInputFiles({ name: 'study.txt', mimeType: 'text/plain', buffer: Buffer.from(content) });
    await expect(page.getByRole('link', { name: 'study.txt', exact: true }).first()).toBeVisible();
    const files = await request.get(`${apiUrl}/v1/courses/${folder.id}/files`, { headers: auth });
    const [file] = await files.json();
    expect(file.status).toBe('uploaded');
    const download = await request.get(`${apiUrl}/v1/courses/${folder.id}/files/${file.id}/content`, { headers: auth });
    expect(await download.text()).toBe(content);

    // Simulate a failed request, then exercise the real idempotent discard endpoint.
    await page.route(`${apiUrl}/v1/courses/${folder.id}/files/uploads/*`, async (route) => {
      if (route.request().method() !== 'PUT') { await route.continue(); return; }
      await route.fulfill({ status: 503, json: { error: { code: 'upload_pending',
        message: "The upload couldn't finish. Try again or remove it." } },
        headers: { 'Access-Control-Allow-Origin': '*' } });
    });
    await picker.setInputFiles({ name: 'failed.txt', mimeType: 'text/plain', buffer: Buffer.from('Failed fixture.') });
    await expect(page.getByRole('button', { name: 'Remove failed upload failed.txt', exact: true })).toBeVisible();
    await page.getByRole('button', { name: 'Remove failed upload failed.txt', exact: true }).click();
    await expect(page.getByText('failed.txt', { exact: true })).toHaveCount(0);
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(page.getByText(/Storage cleanup is pending|Retry permanent deletion/)).toHaveCount(0);
    await page.reload();
    await expect(page.getByRole('link', { name: 'study.txt', exact: true }).first()).toBeVisible();
    await expect(page.getByText('failed.txt', { exact: true })).toHaveCount(0);
  } finally {
    const deleted = await request.delete(`${apiUrl}/v1/courses/${folder.id}`, { headers: auth });
    expect(deleted.status()).toBe(204);
    await request.delete(`${authUrl}/auth/v1/admin/users/${user.id}`, { headers: admin });
  }
});
