import { expect, test, type Page } from '@playwright/test';

// The backend runs with deterministic fixture providers. Their output is a fixed
// sentence, so these tests verify the application, not recognition quality.

function sineWav(seconds: number, rate = 16_000): Buffer {
  const samples = Math.floor(seconds * rate);
  const buffer = Buffer.alloc(44 + samples * 2);
  buffer.write('RIFF', 0);
  buffer.writeUInt32LE(36 + samples * 2, 4);
  buffer.write('WAVE', 8);
  buffer.write('fmt ', 12);
  buffer.writeUInt32LE(16, 16);
  buffer.writeUInt16LE(1, 20);
  buffer.writeUInt16LE(1, 22);
  buffer.writeUInt32LE(rate, 24);
  buffer.writeUInt32LE(rate * 2, 28);
  buffer.writeUInt16LE(2, 32);
  buffer.writeUInt16LE(16, 34);
  buffer.write('data', 36);
  buffer.writeUInt32LE(samples * 2, 40);
  for (let i = 0; i < samples; i++) {
    buffer.writeInt16LE(Math.round(8000 * Math.sin((2 * Math.PI * 440 * i) / rate)), 44 + i * 2);
  }
  return buffer;
}

async function recordWithMicrophone(page: Page, ms = 1500) {
  await page.getByRole('button', { name: 'Start recording' }).click();
  await expect(page.getByRole('button', { name: 'Stop recording' })).toBeVisible();
  await page.waitForTimeout(ms);
  await page.getByRole('button', { name: 'Stop recording' }).click();
  await expect(page.getByTestId('preview')).toBeVisible();
}

async function deleteAllHistory(page: Page) {
  const items = await page.request.get('/api/history?limit=200').then((r) => r.json());
  for (const item of items.items as { id: string }[]) {
    await page.request.delete(`/api/recordings/${item.id}`);
  }
}

test.describe('desktop workflow', () => {
  test.beforeEach(async ({ page }) => {
    await deleteAllHistory(page);
  });

  test('record, transcribe, correct, review history and delete', async ({ page }) => {
    await page.goto('/');
    await page.getByLabel('Provider', { exact: true }).selectOption('fixture_a');

    // No audio is uploaded before the user asks for a transcription.
    const uploads: string[] = [];
    page.on('request', (req) => {
      if (req.method() === 'POST') uploads.push(req.url());
    });
    await recordWithMicrophone(page);
    expect(uploads).toEqual([]);

    // The preview element received a playable recording from the real MediaRecorder.
    const duration = await page
      .getByTestId('preview')
      .evaluate(async (el: HTMLAudioElement) => {
        if (el.readyState < 1) await new Promise((r) => el.addEventListener('loadedmetadata', r, { once: true }));
        return el.duration;
      });
    expect(duration).toBeGreaterThan(0);

    await page.getByRole('button', { name: 'Transcribe' }).click();
    const results = page.getByTestId('results');
    await expect(results.getByTestId('result-text')).toHaveText(
      'Fixture A: Morgen fahre ich mit dem Zug nach Zürich.',
    );
    expect(uploads).toHaveLength(1);

    // Correct the text and save it as the reference.
    await page.getByTestId('reference-input').fill('Morgen fahre ich mit dem Zug nach Zürich.');
    await page.getByRole('button', { name: 'Save correction' }).click();
    await expect(page.getByText('Correction saved as reference.')).toBeVisible();
    // Two inserted words ("Fixture A") over eight reference words.
    await expect(page.getByTestId('evaluation')).toContainText('WER 25.0 %');
    await expect(results.getByTestId('result-text')).toHaveText(
      'Fixture A: Morgen fahre ich mit dem Zug nach Zürich.',
    );

    // History survives a page reload (it lives in the server database).
    await page.reload();
    const item = page.getByTestId('history-item');
    await expect(item).toHaveCount(1);
    await expect(item).toContainText('Corrected reference: Morgen fahre ich mit dem Zug nach Zürich.');

    await item.getByRole('button', { name: 'Open' }).click();
    await expect(page.getByTestId('result-text')).toBeVisible();

    await item.getByRole('button', { name: /Delete recording/ }).click();
    await item.getByRole('button', { name: 'Delete permanently' }).click();
    await expect(page.getByTestId('history-item')).toHaveCount(0);
    await expect(page.getByTestId('results')).toHaveCount(0);
    const history = await page.request.get('/api/history').then((r) => r.json());
    expect(history.total).toBe(0);
  });

  test('compare two providers on the same recording', async ({ page }) => {
    await page.goto('/');
    await page.getByRole('radio', { name: 'Compare' }).click();
    await page.getByLabel('Provider A').selectOption('fixture_a');
    await page.getByLabel('Provider B').selectOption('fixture_b');
    await recordWithMicrophone(page, 1000);
    await page.getByRole('button', { name: 'Compare' }).click();

    const cards = page.getByTestId('result-card');
    await expect(cards).toHaveCount(2);
    await expect(cards.nth(0)).toContainText('Fixture A: Morgen fahre ich mit dem Zug nach Zürich.');
    await expect(cards.nth(1)).toContainText('Fixture B: Morgen fahre ich mit dem Bus nach Zürich.');

    const history = await page.request.get('/api/history').then((r) => r.json());
    expect(history.total).toBe(1);
    const transcriptions = history.items[0].transcriptions;
    expect(transcriptions).toHaveLength(2);
    expect(new Set(transcriptions.map((t: { recording_id: string }) => t.recording_id)).size).toBe(1);

    await page.getByTestId('reference-input').fill('Morgen fahre ich mit dem Zug nach Zürich.');
    await page.getByRole('button', { name: 'Save correction' }).click();
    const evaluations = page.getByTestId('evaluation');
    await expect(evaluations).toHaveCount(2);
    await expect(evaluations.nth(0)).toContainText('WER 25.0 %');
    await expect(evaluations.nth(1)).toContainText('WER 37.5 %');
  });

  test('upload an audio file instead of recording', async ({ page }) => {
    await page.goto('/');
    await page.getByLabel('Provider', { exact: true }).selectOption('fixture_b');
    await page.getByTestId('file-input').setInputFiles({
      name: 'sample.wav',
      mimeType: 'audio/wav',
      buffer: sineWav(1.2),
    });
    await expect(page.getByText('File: sample.wav')).toBeVisible();
    await page.getByRole('radio', { name: 'Swiss German (dialect)' }).click();
    await page.getByRole('button', { name: 'Transcribe' }).click();
    await expect(page.getByTestId('result-text')).toHaveText('Fixture B: Morn fahr ich mit em Bus uf Züri.');
    const history = await page.request.get('/api/history').then((r) => r.json());
    expect(history.items[0].source).toBe('upload');
    expect(history.items[0].duration_seconds).toBeCloseTo(1.2, 1);
  });

  test('server rejects a non-audio upload with a clear error', async ({ page }) => {
    await page.goto('/');
    await page.getByLabel('Provider', { exact: true }).selectOption('fixture_a');
    await page.getByTestId('file-input').setInputFiles({
      name: 'notes.txt',
      mimeType: 'text/plain',
      buffer: Buffer.from('not audio'),
    });
    await page.getByRole('button', { name: 'Transcribe' }).click();
    await expect(page.getByRole('alert')).toContainText('Unsupported file type');
  });

  test('API documentation and client bundle hygiene', async ({ page }) => {
    const docs = await page.request.get('/docs');
    expect(docs.ok()).toBe(true);
    const spec = await page.request.get('/openapi.json').then((r) => r.json());
    expect(Object.keys(spec.paths)).toContain('/api/transcriptions');

    await page.goto('/');
    const scripts = await page.locator('script[src]').evaluateAll((els) =>
      els.map((el) => (el as HTMLScriptElement).src),
    );
    expect(scripts.length).toBeGreaterThan(0);
    for (const src of scripts) {
      const body = await page.request.get(src).then((r) => r.text());
      expect(body).not.toMatch(/sk-[A-Za-z0-9_-]{16,}/);
      expect(body).not.toContain('OPENAI_API_KEY');
    }
    const headers = (await page.request.get('/')).headers();
    expect(headers['content-security-policy']).toContain("default-src 'self'");
  });
});

test.describe('mobile viewport (Chromium emulation, not Safari) @mobile', () => {
  test('layout fits the screen and the record button is above the fold', async ({ page }) => {
    await page.goto('/');
    const mic = page.getByRole('button', { name: 'Start recording' });
    await expect(mic).toBeVisible();
    const box = await mic.boundingBox();
    const viewport = page.viewportSize();
    expect(box && viewport && box.y + box.height < viewport.height).toBe(true);
    expect(box && box.width >= 44 && box.height >= 44).toBe(true);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(0);

    await page.getByLabel('Provider', { exact: true }).selectOption('fixture_a');
    await recordWithMicrophone(page, 800);
    await page.getByRole('button', { name: 'Transcribe' }).click();
    await expect(page.getByTestId('result-text')).toBeVisible();
    const overflowAfter = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflowAfter).toBeLessThanOrEqual(0);
    await page.request.delete(`/api/recordings/${(await page.request.get('/api/history').then((r) => r.json())).items[0].id}`);
  });
});
