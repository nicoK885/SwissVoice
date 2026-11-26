import { expect, test, type Page } from '@playwright/test';

// Real backend, synthetic microphone and explicitly labelled deterministic fixture
// providers: these tests validate the app, not Swiss German recognition quality.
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
async function recordWithMicrophone(page: Page, ms = 1000) {
  await page.getByRole('button', { name: 'Aufnahme starten' }).click();
  await expect(page.getByRole('button', { name: 'Aufnahme stoppen' })).toBeVisible();
  await page.waitForTimeout(ms);
  await page.getByRole('button', { name: 'Aufnahme stoppen' }).click();
  await expect(page.getByTestId('preview')).toBeVisible();
}
async function advanced(page: Page) {
  await page.getByText('Erweitert: Anbieter, Vergleich und Ausgabe', { exact: true }).click();
}
async function retention(page: Page) {
  await page.getByText('Einstellungen', { exact: true }).click();
  await page.getByRole('checkbox', { name: /Aufnahmen auf meinem PC aufbewahren/ }).check();
}
async function deleteAllHistory(page: Page) {
  const history = await page.request.get('/api/history?limit=200').then((r) => r.json());
  for (const item of history.items as { id: string }[]) await page.request.delete('/api/recordings/' + item.id);
}

test.describe('desktop workflow', () => {
  test.beforeEach(async ({ page }) => { await deleteAllHistory(page); });

  test('record, automatically transcribe, accept edited text, reopen retained audio and delete', async ({ page }) => {
    await page.goto('/');
    await retention(page);
    const uploads: string[] = [];
    page.on('request', (req) => {
      if (req.method() === 'POST' && req.url().endsWith('/api/transcriptions')) uploads.push(req.url());
    });
    await page.getByRole('button', { name: 'Aufnahme starten' }).click();
    await page.waitForTimeout(1000);
    expect(uploads).toEqual([]);
    await page.getByRole('button', { name: 'Aufnahme stoppen' }).click();
    await expect(page.getByTestId('review-text')).toHaveText('Fixture A: Morgen fahre ich mit dem Zug nach Zürich.');
    expect(uploads).toHaveLength(1);
    const duration = await page.getByTestId('preview').evaluate(async (el: HTMLAudioElement) => {
      if (el.readyState < 1) await new Promise((resolve) => el.addEventListener('loadedmetadata', resolve, { once: true }));
      return el.duration;
    });
    expect(duration).toBeGreaterThan(0);

    await page.getByRole('button', { name: 'Ändern', exact: true }).click();
    await page.getByLabel('Deinen Text ändern').fill('Morgen fahre ich mit dem Zug nach Zürich.');
    await page.getByRole('button', { name: 'Änderung übernehmen' }).click();
    await expect(page.getByTestId('quick-review')).toContainText('Übernommen');
    let history = await page.request.get('/api/history').then((r) => r.json());
    expect(history.items[0].transcriptions[0].review.accepted_text).toBe('Morgen fahre ich mit dem Zug nach Zürich.');
    expect(history.items[0].transcriptions[0].review.verified_against_audio).toBe(false);
    expect(history.items[0].reference_standard_german).toBeNull();
    expect(history.items[0].transcriptions[0].text).toBe('Fixture A: Morgen fahre ich mit dem Zug nach Zürich.');

    await page.reload();
    const item = page.getByTestId('history-item');
    await expect(item).toHaveCount(1);
    await expect(item).toContainText('Übernommen');
    await item.getByRole('button', { name: 'Öffnen' }).click();
    await expect(page.getByTestId('review-text')).toHaveText('Morgen fahre ich mit dem Zug nach Zürich.');
    await page.getByRole('button', { name: 'Aufnahme anhören' }).click();
    await expect(page.getByTestId('saved-audio')).toBeVisible();
    await expect.poll(() => page.getByTestId('saved-audio').evaluate((el: HTMLAudioElement) => el.readyState)).toBeGreaterThanOrEqual(1);
    expect(await page.getByTestId('saved-audio').getAttribute('src')).toMatch(/^blob:/);

    await page.getByRole('button', { name: 'Später', exact: true }).click();
    await expect(page.getByTestId('quick-review')).toContainText('Für später');
    await item.getByRole('button', { name: /Aufnahme vom .* löschen/ }).click();
    await item.getByRole('button', { name: 'Endgültig löschen' }).click();
    await expect(page.getByTestId('history-item')).toHaveCount(0);
    await expect(page.getByTestId('quick-review')).toHaveCount(0);
    history = await page.request.get('/api/history').then((r) => r.json());
    expect(history.total).toBe(0);
  });

  test('abort without upload and delete current retained recording directly', async ({ page }) => {
    await page.goto('/');
    await retention(page);
    const uploads: string[] = [];
    page.on('request', (req) => {
      if (req.method() === 'POST' && req.url().endsWith('/api/transcriptions')) uploads.push(req.url());
    });
    await page.getByRole('button', { name: 'Aufnahme starten' }).click();
    await page.waitForTimeout(400);
    await page.getByRole('button', { name: 'Aufnahme abbrechen' }).click();
    await expect(page.getByRole('button', { name: 'Aufnahme starten' })).toBeEnabled();
    expect(uploads).toHaveLength(0);
    expect((await page.request.get('/api/history').then((r) => r.json())).total).toBe(0);
    await recordWithMicrophone(page);
    await expect(page.getByTestId('review-text')).toBeVisible();
    const history = await page.request.get('/api/history').then((r) => r.json());
    const id = history.items[0].id;
    expect((await page.request.get('/api/recordings/' + id + '/audio')).ok()).toBe(true);
    await page.getByRole('button', { name: 'Aufnahme löschen', exact: true }).click();
    await expect(page.getByTestId('quick-review')).toHaveCount(0);
    await expect(page.getByTestId('preview')).toHaveCount(0);
    await expect(page.getByTestId('history-item')).toHaveCount(0);
    expect((await page.request.get('/api/recordings/' + id + '/audio')).status()).toBe(404);
  });

  test('compare two providers and deliberately save an audio-verified reference', async ({ page }) => {
    await page.goto('/');
    await retention(page);
    await advanced(page);
    await page.getByRole('radio', { name: 'Compare' }).click();
    await page.getByLabel('Provider A').selectOption('fixture_a');
    await page.getByLabel('Provider B').selectOption('fixture_b');
    await recordWithMicrophone(page);
    await expect(page.getByTestId('quick-review')).toHaveCount(0);
    await page.getByRole('button', { name: 'Compare', exact: true }).click();
    const cards = page.getByTestId('result-card');
    await expect(cards).toHaveCount(2);
    await expect(cards.nth(0)).toContainText('Fixture A: Morgen fahre ich mit dem Zug nach Zürich.');
    await expect(cards.nth(1)).toContainText('Fixture B: Morgen fahre ich mit dem Bus nach Zürich.');
    const history = await page.request.get('/api/history').then((r) => r.json());
    expect(history.total).toBe(1);
    expect(new Set(history.items[0].transcriptions.map((t: { recording_id: string }) => t.recording_id)).size).toBe(1);
    await page.getByTestId('reference-input').fill('Morgen fahre ich mit dem Zug nach Zürich.');
    await page.getByRole('button', { name: 'Save correction' }).click();
    await expect(page.getByText('Correction saved as reference.')).toBeVisible();
    const evaluations = page.getByTestId('evaluation');
    await expect(evaluations).toHaveCount(2);
    await expect(evaluations.nth(0)).toContainText('WER 25.0 %');
    await expect(evaluations.nth(1)).toContainText('WER 37.5 %');
  });

  test('upload a file and retain advanced dialect settings', async ({ page }) => {
    await page.goto('/');
    await advanced(page);
    await page.getByLabel('Provider', { exact: true }).selectOption('fixture_b');
    await page.getByTestId('file-input').setInputFiles({
      name: 'sample.wav', mimeType: 'audio/wav', buffer: sineWav(1.2),
    });
    await expect(page.getByText('Datei: sample.wav', { exact: false })).toBeVisible();
    await page.getByRole('radio', { name: 'Swiss German (dialect)' }).click();
    await page.getByRole('button', { name: 'Transcribe', exact: true }).click();
    await expect(page.getByTestId('result-text')).toHaveText('Fixture B: Morn fahr ich mit em Bus uf Züri.');
    const history = await page.request.get('/api/history').then((r) => r.json());
    expect(history.items[0].source).toBe('upload');
    expect(history.items[0].duration_seconds).toBeCloseTo(1.2, 1);
    expect(history.items[0].audio_retained).toBe(false);
  });

  test('server rejects a non-audio upload and leaves an explicit retry', async ({ page }) => {
    await page.goto('/');
    await page.getByTestId('file-input').setInputFiles({
      name: 'notes.txt', mimeType: 'text/plain', buffer: Buffer.from('not audio'),
    });
    await page.getByRole('button', { name: 'Datei transkribieren' }).click();
    await expect(page.getByRole('alert')).toContainText('Unsupported file type');
    await expect(page.getByTestId('preview')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Nochmals versuchen' })).toBeEnabled();
  });

  test('API documentation and client bundle hygiene', async ({ page }) => {
    expect((await page.request.get('/docs')).ok()).toBe(true);
    const spec = await page.request.get('/openapi.json').then((r) => r.json());
    expect(Object.keys(spec.paths)).toContain('/api/transcriptions/{transcription_id}/review');
    await page.goto('/');
    const scripts = await page.locator('script[src]').evaluateAll((els) => els.map((el) => (el as HTMLScriptElement).src));
    expect(scripts.length).toBeGreaterThan(0);
    for (const src of scripts) {
      const body = await page.request.get(src).then((r) => r.text());
      expect(body).not.toMatch(/sk-[A-Za-z0-9_-]{16,}/);
      expect(body).not.toContain('OPENAI_API_KEY');
    }
    expect((await page.request.get('/')).headers()['content-security-policy']).toContain("default-src 'self'");
    const assistantStatus = await page.request.get('/api/assistant').then((r) => r.json());
    expect(assistantStatus.available).toBe(false);
  });
});

test.describe('mobile viewport (Chromium emulation, not Safari) @mobile', () => {
  test('record and review fit a 390px phone viewport with touch targets', async ({ page }) => {
    await deleteAllHistory(page);
    await page.goto('/');
    const mic = page.getByRole('button', { name: 'Aufnahme starten' });
    await expect(mic).toBeVisible();
    const box = await mic.boundingBox();
    const viewport = page.viewportSize();
    expect(box && viewport && box.y + box.height < viewport.height).toBe(true);
    expect(box && box.width >= 44 && box.height >= 44).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    await recordWithMicrophone(page, 800);
    await expect(page.getByTestId('review-text')).toBeVisible();
    for (const label of ['Passt', 'Ändern', 'Später']) {
      const target = await page.getByRole('button', { name: label, exact: true }).boundingBox();
      expect(target && target.width >= 44 && target.height >= 44).toBe(true);
    }
    await page.getByRole('button', { name: 'Passt', exact: true }).click();
    await expect(page.getByTestId('quick-review')).toContainText('Übernommen');
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    await page.screenshot({ path: 'test-results/mobile-review.png', fullPage: true });
    await deleteAllHistory(page);
  });
});
