import { randomUUID } from 'node:crypto';
import { expect, test } from '@playwright/test';
import { publicEnv, readRootEnv } from '../root-env';

test('subscription checkout, included AI, BYOK switching and customer portal', async ({ page, request }) => {
  const root = readRootEnv();
  const env = publicEnv(root);
  const authUrl = env.NEXT_PUBLIC_SUPABASE_URL;
  const apiUrl = env.NEXT_PUBLIC_API_URL;
  const adminKey = process.env.SUPABASE_STORAGE_KEY ?? root.SUPABASE_STORAGE_KEY;
  if (!authUrl || !apiUrl || !adminKey || !/^http:\/\/127\.0\.0\.1:\d+$/.test(authUrl)
    || !/^http:\/\/127\.0\.0\.1:\d+$/.test(apiUrl)) throw new Error('Billing UI tests require disposable loopback services.');
  const email = `billing-${randomUUID()}@example.com`;
  const password = `Local-${randomUUID()}`;
  const headers = { apikey: adminKey, Authorization: `Bearer ${adminKey}` };
  const response = await request.post(`${authUrl}/auth/v1/admin/users`, { headers,
    data: { email, password, email_confirm: true } });
  expect(response.ok()).toBeTruthy();
  const user = await response.json();
  let active = false;
  let mode = 'pro';
  let checkout = false;
  try {
    await page.route(`${apiUrl}/**`, async (route) => {
      const path = new URL(route.request().url()).pathname;
      let json: unknown = [];
      if (path === '/v1/billing/status') json = {
        configured: true, environment: 'test_mode', active, status: active ? 'active' : 'none',
        paid_until: '2027-02-02T00:00:00Z', cancel_at_period_end: false, can_manage: active,
        model: 'gpt-6.1-terra', daily_request_limit: 100, daily_output_token_limit: 100000,
        requests_today: 0, access_mode: mode, price: { amount: 999, currency: 'USD', name: 'LockIn Pro' },
      };
      if (path === '/v1/limits') json = { max_upload_bytes: 26214400, allowed_extensions: ['txt'] };
      if (path === '/v1/ai/connections') json = {
        catalog: [{ id: 'openai', name: 'OpenAI', models: [{ id: 'gpt-6.1-terra', name: 'GPT-6.1 Terra', vision: true }] }],
        connections: [], default_provider: null, access_mode: active ? mode : 'byok',
        managed: { active, provider: 'openai', model: 'gpt-6.1-terra' },
      };
      if (path === '/v1/billing/checkout' && route.request().method() === 'POST') { checkout = true; json = { url: 'https://checkout.dodopayments.com/lockin-test' }; }
      if (path === '/v1/billing/portal') json = { url: 'https://customer.dodopayments.com/lockin-test' };
      if (path === '/v1/billing/access' && route.request().method() === 'PUT') { mode = route.request().postDataJSON().access_mode; json = {}; }
      await route.fulfill({ json, headers: { 'Access-Control-Allow-Origin': '*',
        'Access-Control-Allow-Headers': 'Authorization,Content-Type', 'Access-Control-Allow-Methods': 'GET,POST,PUT,OPTIONS' } });
    });
    // Both provider pages are intercepted: this test never opens a real payment flow.
    await page.route('https://checkout.dodopayments.com/lockin-test', (route) => route.fulfill({
      contentType: 'text/html', body: '<h1>Test checkout</h1>',
    }));
    await page.route('https://customer.dodopayments.com/lockin-test', (route) => route.fulfill({
      contentType: 'text/html', body: '<h1>Test customer portal</h1>',
    }));
    await page.goto('/sign-in');
    await page.getByLabel('Email', { exact: true }).fill(email);
    await page.getByLabel('Password', { exact: true }).fill(password);
    await page.getByRole('button', { name: 'Sign in with email' }).click();
    await expect(page.getByRole('heading', { name: 'Study workspace' })).toBeVisible();
    await page.goto('/workspace/settings');
    await page.getByRole('button', { name: 'Subscribe monthly', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Test checkout' })).toBeVisible();
    expect(checkout).toBeTruthy();
    active = true;
    await page.goto('/workspace/settings?billing=return');
    await expect(page.locator('.subscription-access')).toContainText('Active');
    await expect(page.getByRole('button', { name: 'Use included AI', exact: true })).toBeVisible();
    await expect(page.getByLabel('API key', { exact: true })).toHaveCount(0);
    await page.getByRole('button', { name: 'Use my own API key', exact: true }).click();
    await expect(page.getByLabel('API key', { exact: true })).toBeVisible();
    await page.getByRole('button', { name: 'Use included AI', exact: true }).click();
    await expect(page.getByLabel('API key', { exact: true })).toHaveCount(0);
    await page.goto('/workspace/chat');
    await expect(page.getByLabel('Provider and model')).toHaveValue('openai/gpt-6.1-terra');
    await page.goto('/workspace/settings');
    await page.getByRole('button', { name: 'Manage subscription', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Test customer portal' })).toBeVisible();
  } finally {
    await request.delete(`${authUrl}/auth/v1/admin/users/${user.id}`, { headers });
  }
});
