import { randomUUID } from 'node:crypto';
import { expect, test } from '@playwright/test';
import { publicEnv, readRootEnv } from '../root-env';

const studyText = [
  'An ecosystem is a network of living organisms and their physical surroundings.',
  'Primary succession begins on newly exposed rock without developed soil.',
  'A keystone species has an unusually large impact on community structure.',
  'Carrying capacity is the maximum population the available resources can support.',
  'Biodiversity includes genetic variation, species richness, and ecosystem diversity.',
  'A trophic level describes the feeding position of an organism in a food web.',
  'The nitrogen cycle transfers nitrogen between organisms, soil, water, and the atmosphere.',
  'An ecological niche describes the conditions and resources a species uses to survive.',
  'Photosynthesis converts light energy into chemical energy stored in sugars.',
  'The growth equation is $N = N_0 e^{rt}$.',
].join('\n');

test('student completes the course learning loop and recovers notebook edits', async ({ page, context, request }, testInfo) => {
  test.setTimeout(100_000);
  const rootEnv = readRootEnv();
  const env = publicEnv(rootEnv);
  const url = env.NEXT_PUBLIC_SUPABASE_URL;
  const api = env.NEXT_PUBLIC_API_URL;
  const publicKey = env.NEXT_PUBLIC_SUPABASE_KEY;
  const adminKey = process.env.SUPABASE_STORAGE_KEY ?? rootEnv.SUPABASE_STORAGE_KEY;
  if (!url || !api || !publicKey || !adminKey || !/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(url)) {
    throw new Error('Learning browser tests require a disposable local Supabase stack.');
  }
  const email = `learn-${randomUUID()}@example.com`;
  const password = `Local-${randomUUID()}`;
  const admin = { apikey: adminKey, ...(adminKey.startsWith('eyJ') ? { Authorization: `Bearer ${adminKey}` } : {}) };
  const response = await request.post(`${url}/auth/v1/admin/users`, {
    headers: admin, data: { email, password, email_confirm: true },
  });
  expect(response.ok()).toBeTruthy();
  const authToken = await request.post(`${url}/auth/v1/token?grant_type=password`, { headers: { apikey: publicKey }, data: { email, password } });
  expect(authToken.ok()).toBeTruthy();
  const auth = { Authorization: `Bearer ${(await authToken.json()).access_token}` };
  expect((await request.put(`${api}/v1/ai/connections/openai`, { headers: auth,
    data: { model: 'gpt-6.1-terra', key: 'synthetic-browser-key-1234' },
  })).ok()).toBeTruthy();
  const sections = page.getByRole('navigation', { name: 'Course workspace' });
  const activity = page.getByRole('region', { name: 'Learning jobs' });
  try {
    await page.goto('/sign-in');
    await page.getByLabel('Email', { exact: true }).fill(email);
    await page.getByLabel('Password', { exact: true }).fill(password);
    await page.getByRole('button', { name: 'Sign in with email' }).click();
    await expect(page.getByRole('heading', { name: 'Study workspace' })).toBeVisible();
    await page.getByRole('button', { name: 'Create folder' }).first().click();
    await page.getByLabel('Folder name').fill('Ecology seminar');
    await page.getByRole('dialog').getByRole('button', { name: 'Create folder' }).click();
    await expect(page.getByRole('heading', { name: 'Ecology seminar' })).toBeVisible();
    await page.getByTestId('material-picker').setInputFiles({ name: 'Ecology.txt', mimeType: 'text/plain', buffer: Buffer.from(studyText) });
    const material = page.getByRole('listitem').filter({ hasText: 'Ecology.txt' });
    await material.getByRole('button', { name: 'Process file' }).click();
    await expect(material.getByText('Ready', { exact: true })).toBeVisible({ timeout: 25_000 });
    await material.getByText('Study actions').click();
    await material.getByRole('button', { name: 'Generate notes' }).click();
    await page.getByRole('checkbox', { name: /Share study material with the selected AI provider/ }).check();
    await page.getByRole('dialog').getByRole('button', { name: 'Generate notes' }).click();
    await activity.getByRole('button', { name: 'Open draft' }).click();
    const draft = page.getByRole('dialog');
    await expect(draft.getByRole('textbox', { name: 'Draft content' })).toContainText('An ecosystem');
    await draft.getByRole('button', { name: 'Save draft as note' }).click();
    const title = page.getByRole('textbox', { name: 'Note title' });
    const editor = page.getByRole('textbox', { name: 'Note content' });
    await expect(editor).toContainText('An ecosystem');
    await title.fill('Field notes');
    await editor.press('Control+End');
    await editor.press('Enter');
    await editor.pressSequentially('My field observation.');
    await page.getByRole('button', { name: 'Inline math' }).click();
    await page.getByLabel('LaTeX', { exact: true }).fill('x^2');
    await page.getByRole('button', { name: 'Save equation' }).click();
    await expect(editor.locator('.katex').last()).toBeVisible();
    await expect(page.getByText('Saved', { exact: true })).toBeVisible();
    await page.getByText('Attachments', { exact: true }).click();
    await page.getByLabel('Course material to attach').selectOption({ label: 'Ecology.txt' });
    await page.getByRole('button', { name: 'Attach material' }).click();
    const attachedFile = page.getByRole('list', { name: 'Note attachments' }).getByRole('button', { name: 'Ecology.txt', exact: true });
    await expect(attachedFile).toBeVisible();
    const attachedDownload = page.waitForEvent('download');
    await attachedFile.click();
    expect((await attachedDownload).suggestedFilename()).toBe('Ecology.txt');
    const noteUrl = page.url();
    const notePut = /\/learning\/notes\/[0-9a-f-]+$/;
    await page.route(notePut, async (route) => {
      if (route.request().method() === 'PUT') await route.abort('internetdisconnected');
      else await route.continue();
    });
    await title.fill('Recovered field notes');
    await expect(page.getByText('Save failed', { exact: true })).toBeVisible();
    await page.unroute(notePut);
    await page.reload();
    await expect(title).toHaveValue('Recovered field notes');
    await expect(page.getByText('Saved', { exact: true })).toBeVisible();
    await expect(editor).toContainText('My field observation.');

    const secondTab = await context.newPage();
    try {
      await secondTab.goto(noteUrl);
      const secondTitle = secondTab.getByRole('textbox', { name: 'Note title' });
      await expect(secondTitle).toHaveValue('Recovered field notes');
      await title.fill('Field notes in first tab');
      await expect(page.getByText('Saved', { exact: true })).toBeVisible();
      await secondTitle.fill('Different edit from second tab');
      await expect(secondTab.getByText('Editing conflict', { exact: true })).toBeVisible();
      await secondTab.getByRole('button', { name: 'Save my edits as a copy' }).click();
      await expect(secondTitle).toHaveValue('Different edit from second tab (recovered)');
      await expect(title).toHaveValue('Field notes in first tab');
    } finally {
      await secondTab.close();
    }
    await sections.getByRole('button', { name: 'Progress' }).click();
    await page.getByRole('button', { name: 'New topic' }).click();
    await page.getByRole('textbox', { name: 'Topic name', exact: true }).fill('Ecosystems');
    await page.getByLabel(/Learning objectives/).fill('Explain succession');
    await page.getByLabel('Ecology.txt', { exact: true }).check();
    await page.getByRole('button', { name: 'Save topic' }).click();
    await expect(page.getByText('No assessment evidence')).toBeVisible();
    await page.getByRole('button', { name: 'Practice topic' }).click();
    await page.getByRole('checkbox', { name: /Share study material with the selected AI provider/ }).check();
    await page.getByRole('dialog').getByRole('button', { name: 'Generate quiz' }).click();
    await activity.getByRole('button', { name: 'Open quiz' }).click();
    await expect(page.getByText(/Question 1 of 5/)).toBeVisible();
    const options = page.getByRole('radio');
    await options.first().check();
    const firstChoice = await options.first().getAttribute('name');
    await expect(page.getByText('Progress saved', { exact: true })).toBeVisible();
    await page.reload();
    await expect(page.getByRole('radio').first()).toBeChecked();
    expect(await page.getByRole('radio').first().getAttribute('name')).toBe(firstChoice);
    await page.getByRole('button', { name: 'Next question' }).click();
    await expect(page.getByText(/Question 2 of 5/)).toBeVisible();
    await page.getByRole('radio').last().check();
    page.once('dialog', (dialog) => dialog.accept());
    await page.getByRole('button', { name: 'Submit quiz' }).click();
    await expect(page.locator('.score-strip strong')).toHaveText(/\d+%/);
    const firstResult = page.locator('.quiz-results > li').filter({ hasText: 'Question 1 · Multiple choice' });
    await firstResult.getByText(/Question 1 · Multiple choice/).click();
    const sources = firstResult.getByLabel('Supporting citations');
    await sources.getByText(/Ecology.txt/).click();
    await expect(sources.getByLabel('Supporting excerpt')).toContainText('An ecosystem');
    await sections.getByRole('button', { name: 'Progress' }).click();
    await page.getByText('Evidence and topic details').click();
    await page.getByRole('button', { name: 'Generate flashcards' }).click();
    await page.getByRole('checkbox', { name: /Share study material with the selected AI provider/ }).check();
    await page.getByRole('dialog').getByRole('button', { name: 'Generate flashcards' }).click();
    await activity.getByRole('button', { name: 'Open deck', exact: true }).click();
    await page.getByRole('button', { name: 'Review due cards' }).click();
    await page.getByRole('button', { name: 'Reveal answer' }).click();
    await page.getByRole('button', { name: 'Good', exact: true }).click();
    await page.getByRole('button', { name: 'Finish review' }).click();
    await sections.getByRole('button', { name: 'Progress' }).click();
    await expect(page.getByText('5 graded questions · 1 attempts · 1 card reviews')).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Flashcard activity' })).toBeVisible();
    await expect(page.getByText('1 of 1 topics assessed')).toBeVisible();
    await page.reload();
    await expect(page.getByText('5 graded questions · 1 attempts · 1 card reviews')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Review attempt' })).toBeVisible();
    expect(await page.locator('body').evaluate((body) => body.scrollWidth <= window.innerWidth)).toBeTruthy();
    await page.goto(noteUrl);
    await expect(title).toHaveValue('Field notes in first tab');
    await expect(editor).toContainText('My field observation.');
    await page.getByText('Attachments', { exact: true }).click();
    await expect(attachedFile).toBeVisible();
    await sections.getByRole('button', { name: 'Mistakes', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Mistake Notebook' })).toBeVisible();
    await expect(page.getByText('Accepted answers').first()).toBeVisible();
    await page.goto('/workspace/progress');
    await page.getByText('Create an exam plan', { exact: true }).click();
    const start = new Date();
    const exam = new Date(start.valueOf() + 7 * 24 * 60 * 60 * 1000);
    await page.getByLabel('Start date').fill(start.toISOString().slice(0, 10));
    await page.getByLabel('Exam date').fill(exam.toISOString().slice(0, 10));
    await page.getByRole('checkbox', { name: 'Ecology seminar' }).check();
    await page.getByRole('button', { name: 'Generate plan' }).click();
    await expect(page.getByText('Proposed', { exact: false }).first()).toBeVisible();
    const task = page.locator('.plan-task-list li').first();
    await task.getByText('Edit task', { exact: true }).click();
    await task.getByRole('combobox', { name: 'Status', exact: true }).selectOption('completed');
    await task.getByRole('button', { name: 'Save task' }).click();
    await page.reload();
    await expect(page.getByText(/min · Completed/)).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('study-plan.png') });
  } finally {
    const token = await request.post(`${url}/auth/v1/token?grant_type=password`, { headers: { apikey: publicKey }, data: { email, password } });
    expect(token.ok()).toBeTruthy();
    const headers = { Authorization: `Bearer ${(await token.json()).access_token}` };
    const courses = await request.get(`${api}/v1/courses`, { headers });
    for (const course of await courses.json()) {
      expect((await request.delete(`${api}/v1/courses/${course.id}`, { headers })).status()).toBe(204);
    }
  }
});
