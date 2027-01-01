import { randomUUID } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { expect, test, type Page } from '@playwright/test';
import { PDFDocument, StandardFonts } from 'pdf-lib';
import { publicEnv, readRootEnv } from '../root-env';

async function login(page: Page, email: string, password: string) {
  await page.getByLabel('Email', { exact: true }).fill(email);
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign in with email' }).click();
  await expect(page.getByRole('heading', { name: 'Study workspace' })).toBeVisible();
}

test('student persists, downloads and manages private course materials', async ({ page, request, isMobile }, testInfo) => {
  test.setTimeout(105_000);
  const rootEnv = readRootEnv();
  const webEnv = publicEnv(rootEnv);
  const url = webEnv.NEXT_PUBLIC_SUPABASE_URL;
  const adminKey = process.env.SUPABASE_STORAGE_KEY ?? rootEnv.SUPABASE_STORAGE_KEY;
  const publicKey = webEnv.NEXT_PUBLIC_SUPABASE_KEY;
  const api = webEnv.NEXT_PUBLIC_API_URL;
  if (!url || !adminKey || !publicKey || !api || !/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(url)) {
    throw new Error('Browser tests require a root .env and a disposable Supabase stack.');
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
    await page.getByLabel('Interface language').selectOption('ko');
    await expect(page.getByRole('heading', { name: '학습 공간' })).toBeVisible();
    await page.reload();
    await expect(page.locator('html')).toHaveAttribute('lang', 'ko');
    await page.getByLabel('화면 언어').selectOption('en');
    await page.getByRole('button', { name: 'Create folder' }).first().click();
    await page.getByLabel('Folder name').fill('Landscape Ecology');
    await page.getByLabel('Description').fill('Readings and field observations');
    await page.getByRole('dialog').getByRole('button', { name: 'Create folder' }).click();
    await expect(page.getByRole('heading', { name: 'Landscape Ecology' })).toBeVisible();
    const picker = page.getByTestId('material-picker');
    await picker.setInputFiles({ name: 'fake.pdf', mimeType: 'application/pdf', buffer: Buffer.from('This is not a PDF.') });
    await expect(page.getByRole('list', { name: 'Upload progress' }).getByRole('alert')).toContainText('does not match its extension');
    await page.getByRole('button', { name: 'Dismiss upload message for fake.pdf' }).click();
    const content = '# Week 1\nRead Chapter Two.\n';
    const knowledge = process.env.RUN_KNOWLEDGE_BROWSER === '1';
    const queuedUpload = knowledge ? page.waitForResponse((response) => response.request().method() === 'PUT'
      && response.url().includes('/files/uploads/') && response.ok()) : null;
    await picker.setInputFiles([
      { name: 'lecture.md', mimeType: 'text/markdown', buffer: Buffer.from(content) },
      { name: 'reading.txt', mimeType: 'text/plain', buffer: Buffer.from('Read pages 1 to 4.') },
    ]);
    if (queuedUpload) expect((await (await queuedUpload).json()).processing.phase).toBe('queued');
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
    if (knowledge) {
      const row = materials.getByRole('listitem').filter({ hasText: 'reading.txt' });
      await expect(row.getByText('Ready', { exact: true })).toBeVisible({ timeout: 20_000 });
      await row.getByRole('link', { name: 'Preview reading.txt' }).click();
      await expect(page.locator('.original-viewer')).toBeVisible();
      await page.getByRole('button', { name: 'Extracted content' }).click();
      await expect(page.getByLabel('Extracted content')).toContainText('Read pages 1 to 4.');
      await page.screenshot({ path: testInfo.outputPath('document.png') });
      await page.getByRole('link', { name: 'Back to folder' }).click();
      await page.getByRole('navigation', { name: 'Course workspace' }).getByRole('button', { name: 'AI Tutor' }).click();
      await page.getByLabel('Search course sources').fill('pages');
      await page.getByRole('button', { name: 'Search sources' }).click();
      await expect(page.getByLabel('Search results').getByRole('button', { name: /reading.txt/ })).toBeVisible();
      await page.getByRole('button', { name: 'New conversation' }).click();
      await page.getByLabel('All indexed materials').uncheck();
      await page.getByLabel('reading.txt', { exact: true }).check();
      await page.getByLabel('Ask a question').fill('What pages should I read?');
      await page.getByRole('button', { name: 'Ask tutor' }).click();
      const cited = page.getByLabel('Citations').getByRole('button', { name: /reading.txt/ });
      await expect(cited).toBeVisible({ timeout: 12_000 });
      await cited.click();
      await expect(page.getByLabel('Supporting text')).toContainText('Read pages 1 to 4.');
      const originalReady = page.waitForEvent('download');
      await page.getByRole('button', { name: 'Download original' }).click();
      expect((await originalReady).suggestedFilename()).toBe('reading.txt');
      await page.reload();
      await expect(cited).toBeVisible();
      await page.getByRole('navigation', { name: 'Course workspace' }).getByRole('button', { name: 'Materials' }).click();
    }
    await page.getByRole('button', { name: 'Delete reading.txt' }).click();
    await page.getByRole('button', { name: 'Confirm deletion' }).click();
    await expect(materials.getByRole('listitem')).toHaveCount(1);
    if (knowledge) {
      await page.getByRole('navigation', { name: 'Course workspace' }).getByRole('button', { name: 'AI Tutor' }).click();
      await expect(page.getByText('Answer removed with its source material.')).toBeVisible();
      await page.getByLabel('Search course sources').fill('pages');
      await page.getByRole('button', { name: 'Search sources' }).click();
      await expect(page.getByText('No matching excerpts.')).toBeVisible();
    }
    if (isMobile) await page.getByLabel('Workspace menu').click();
    await page.getByRole('navigation', { name: 'Workspace', exact: true }).getByRole('link', { name: 'Settings' }).click();
    await page.getByRole('radio', { name: 'Dark' }).check();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
    await page.getByRole('button', { name: 'Sign out' }).click();
    await expect(page).toHaveURL(/\/sign-in$/);
    await page.goto('/workspace/courses');
    await expect(page).toHaveURL(/\/sign-in$/);
    await login(page, email, password);
    await expect(page.getByRole('heading', { name: 'Recent documents' })).toBeVisible();
    await expect(page.getByRole('link', { name: /Week one.md/ })).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('home.png') });
    await page.getByRole('link', { name: 'Landscape Ecology', exact: true }).click();
    await expect(materials.getByText('Week one.md')).toBeVisible();
    await page.getByRole('button', { name: 'Move to Trash' }).click();
    await page.getByRole('button', { name: 'Confirm deletion' }).click();
    await expect(page.getByRole('heading', { name: 'No folders found' })).toBeVisible();
    await page.goto('/workspace/trash');
    await page.getByRole('button', { name: 'Restore' }).click();
    await expect(page.getByRole('heading', { name: 'Trash is empty' })).toBeVisible();
    if (knowledge) {
      await page.goto('/workspace/courses');
      await expect(page.getByRole('heading', { name: 'My Library' })).toBeVisible();
      await expect(page.getByRole('link', { name: /Week one.md/ })).toBeVisible();
      await page.screenshot({ path: testInfo.outputPath('library.png') });
      await page.getByRole('link', { name: 'Landscape Ecology', exact: true }).click();
      const pdf = await PDFDocument.create();
      const font = await pdf.embedFont(StandardFonts.Helvetica);
      pdf.addPage().drawText('Energy conversion: P = I^2 R.', { x: 40, y: 760, size: 18, font });
      pdf.addPage().drawText('Energy storage: A battery stores chemical energy.', { x: 40, y: 760, size: 18, font });
      await picker.setInputFiles({ name: 'Energy.pdf', mimeType: 'application/pdf', buffer: Buffer.from(await pdf.save()) });
      const pdfRow = materials.getByRole('listitem').filter({ hasText: 'Energy.pdf' });
      await expect(pdfRow.getByText('Ready', { exact: true })).toBeVisible({ timeout: 35_000 });
      await pdfRow.getByRole('link', { name: 'Preview Energy.pdf' }).click();
      await page.getByRole('button', { name: 'Explanations', exact: true }).click();
      await page.getByLabel('Explanation language').selectOption('ko');
      await page.getByRole('button', { name: 'Start explanation job' }).click();
      await expect(page.getByText('2 / 2 explained', { exact: false })).toBeVisible({ timeout: 20_000 });
      await expect(page.getByText('Energy conversion: P = I^2 R.', { exact: true })).toBeVisible();
      await page.screenshot({ path: testInfo.outputPath('explanations.png') });
      const exportReady = page.waitForEvent('download');
      await page.getByRole('button', { name: 'Export combined PDF' }).click();
      const exported = await exportReady;
      expect(exported.suggestedFilename()).toEqual('Energy-study.pdf');
      await exported.saveAs(testInfo.outputPath('Energy-study.pdf'));
      const combined = await PDFDocument.load(await readFile((await exported.path())!));
      expect(combined.getPageCount()).toBe(4);
      await page.reload();
      await page.getByRole('button', { name: 'Explanations', exact: true }).click();
      await expect(page.getByText('2 / 2 explained', { exact: false })).toBeVisible();
    }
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
