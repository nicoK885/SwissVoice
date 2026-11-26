import { StrictMode } from 'react';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent, { type UserEvent } from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import { api, type RecordingItem, type Review, type Transcription } from './api';
import { installFetch, installMediaMocks, json, providers, recording, transcription, type Call } from './test/mocks';

const assistant = { available: true, label: 'Claude subscription', reason: null, kind: 'subscription', text_only: true };
const config = { providers, default_language: 'de', max_recording_seconds: 120, max_upload_bytes: 26214400, retain_audio: false };
const review = (update: Partial<Review> = {}): Review => ({
  state: 'pending', accepted_text: null, suggested_text: null, suggestion_status: 'not_requested',
  suggestion_error: null, verified_against_audio: false, updated_at: '2026-10-01T12:00:00Z', ...update,
});
function base(state: { history: RecordingItem[] }, call: Call) {
  if (call.url === '/api/providers') return json(200, config);
  if (call.url === '/api/assistant') return json(200, assistant);
  if (call.url.startsWith('/api/history')) return json(200, { items: state.history, total: state.history.length, limit: 50, offset: 0 });
  return undefined;
}
async function recordClip(user: UserEvent) {
  const start = await screen.findByRole('button', { name: 'Aufnahme starten' });
  await waitFor(() => expect(start).toBeEnabled());
  await user.click(start);
  await user.click(screen.getByRole('button', { name: 'Aufnahme stoppen' }));
  await screen.findByTestId('preview');
}
function installServer(extra?: (call: Call) => ReturnType<typeof json> | undefined) {
  const state = { history: [] as RecordingItem[] };
  const result = installFetch((call) => {
    const custom = extra?.(call);
    if (custom) return custom;
    if (call.url === '/api/transcriptions') {
      const rec = recording({ transcriptions: [transcription({ review: review() })] });
      state.history = [rec];
      return json(201, { recording: rec, transcription: rec.transcriptions[0] });
    }
    if (call.url.endsWith('/review') && call.method === 'PATCH') {
      const update = JSON.parse(call.body as string) as { action: string; text?: string; verified_against_audio?: boolean; reference_style?: 'standard_german' | 'swiss_german' };
      const current = state.history[0]?.transcriptions[0] ?? transcription();
      const updated = { ...current, review: review({
        ...current.review,
        state: update.action === 'accept' ? 'accepted' : update.action === 'defer' ? 'deferred' : 'pending',
        accepted_text: update.text ?? current.review?.accepted_text ?? null,
        verified_against_audio: update.verified_against_audio ?? false,
        reference_style: update.reference_style,
      }) };
      state.history = [recording({ ...state.history[0], transcriptions: [updated] })];
      return json(200, updated);
    }
    if (call.url === '/api/recordings/r1' && call.method === 'DELETE') {
      state.history = state.history.filter((item) => item.id !== 'r1');
      return { status: 204 };
    }
    if (call.url === '/api/recordings/r1') return json(200, state.history[0] ?? recording());
    return base(state, call);
  });
  return { ...result, state };
}

describe('simple recording and review', () => {
  beforeEach(() => { vi.restoreAllMocks(); installMediaMocks(); });

  it('automatically transcribes once locally after stop, with safe default preferences', async () => {
    const user = userEvent.setup();
    const { calls } = installServer();
    const view = render(<StrictMode><App /></StrictMode>);
    await recordClip(user);
    expect(await screen.findByTestId('review-text')).toHaveTextContent('Morgen fahre ich nach Bern.');
    view.rerender(<StrictMode><App /></StrictMode>);
    await user.click(screen.getByText('Einstellungen'));
    await user.click(screen.getByRole('checkbox', { name: /Aufnahmen auf meinem PC aufbewahren/ }));
    const uploads = calls.filter((c) => c.url === '/api/transcriptions');
    expect(uploads).toHaveLength(1);
    const form = uploads[0]?.body as FormData;
    expect(form.get('provider')).toBe('whisper_local');
    expect(form.get('output_style')).toBe('standard_german');
    expect(form.get('context_hint')).toBeNull();
    expect(form.get('retain_audio')).toBe('false');
    expect(calls.filter((c) => c.url.endsWith('/suggestion'))).toHaveLength(0);
    expect(JSON.stringify(localStorage)).not.toContain('Morgen');
  });

  it('cancels a live recording without uploading and permits a new recording', async () => {
    const user = userEvent.setup();
    const { calls } = installServer();
    render(<App />);
    const start = await screen.findByRole('button', { name: 'Aufnahme starten' });
    await waitFor(() => expect(start).toBeEnabled());
    await user.click(start);
    await user.click(screen.getByRole('button', { name: 'Aufnahme abbrechen' }));
    expect(screen.queryByTestId('preview')).not.toBeInTheDocument();
    expect(calls.filter((c) => c.url === '/api/transcriptions')).toHaveLength(0);
    await recordClip(user);
    expect(await screen.findByTestId('review-text')).toBeInTheDocument();
    expect(calls.filter((c) => c.url === '/api/transcriptions')).toHaveLength(1);
  });

  it('deletes a completed recording directly from the review and clears its preview', async () => {
    const user = userEvent.setup();
    const { calls } = installServer();
    render(<App />);
    await recordClip(user);
    await screen.findByTestId('review-text');
    await user.click(screen.getByRole('button', { name: 'Aufnahme löschen' }));
    await waitFor(() => expect(screen.queryByTestId('quick-review')).not.toBeInTheDocument());
    expect(screen.queryByTestId('preview')).not.toBeInTheDocument();
    await waitFor(() => expect(screen.queryByTestId('history-item')).not.toBeInTheDocument());
    expect(calls.filter((c) => c.method === 'DELETE').map((c) => c.url)).toEqual(['/api/recordings/r1']);
  });

  it('discards a recording during transcription and deletes the result without asking Claude', async () => {
    const user = userEvent.setup();
    localStorage.setItem('swissvoice.claudeTextConsent', 'yes');
    const { calls } = installServer();
    let finish: (value: { recording: RecordingItem; transcription: Transcription }) => void = () => undefined;
    const pending = new Promise<{ recording: RecordingItem; transcription: Transcription }>((resolve) => { finish = resolve; });
    vi.spyOn(api, 'transcribe').mockReturnValue(pending);
    render(<App />);
    await recordClip(user);
    await user.click(screen.getByRole('button', { name: 'Verwerfen' }));
    expect(screen.queryByTestId('preview')).not.toBeInTheDocument();
    expect(screen.getByText(/Aufnahme wird verworfen/)).toBeInTheDocument();
    await act(async () => {
      const rec = recording();
      finish({ recording: rec, transcription: rec.transcriptions[0]! });
      await pending;
    });
    await waitFor(() => expect(calls.some((c) => c.method === 'DELETE' && c.url === '/api/recordings/r1')).toBe(true));
    expect(screen.queryByTestId('quick-review')).not.toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith('/suggestion'))).toBe(false);
    await waitFor(() => expect(screen.getByRole('button', { name: 'Aufnahme starten' })).toBeEnabled());
  });

  it('never falls back to automatic cloud recognition when no local model is available', async () => {
    const user = userEvent.setup();
    const { calls } = installServer((call) => call.url === '/api/providers'
      ? json(200, { ...config, providers: providers.filter((p) => p.kind === 'cloud') }) : undefined);
    render(<App />);
    await recordClip(user);
    expect(screen.getByText(/Noch kein lokales Modell verfügbar/)).toBeInTheDocument();
    expect(calls.filter((c) => c.url === '/api/transcriptions')).toHaveLength(0);
  });

  it('keeps the recording after an error and retries only after an explicit tap', async () => {
    const user = userEvent.setup();
    let attempts = 0;
    const { calls } = installServer((call) => call.url === '/api/transcriptions' && ++attempts === 1
      ? json(503, { error: { code: 'unavailable', message: 'Synthetic provider unavailable' } }) : undefined);
    render(<App />);
    await recordClip(user);
    expect(await screen.findByRole('alert')).toHaveTextContent('Deine Aufnahme bleibt hier erhalten');
    expect(screen.getByTestId('preview')).toHaveAttribute('src', 'blob:fake-preview');
    expect(calls.filter((c) => c.url === '/api/transcriptions')).toHaveLength(1);
    await user.click(screen.getByRole('button', { name: 'Nochmals versuchen' }));
    expect(await screen.findByTestId('review-text')).toHaveTextContent('Morgen');
    expect(calls.filter((c) => c.url === '/api/transcriptions')).toHaveLength(2);
  });

  it('remembers opt-in preferences and marks the optional suggestion without changing raw text', async () => {
    const user = userEvent.setup();
    localStorage.setItem('swissvoice.retainAudio', 'yes');
    localStorage.setItem('swissvoice.claudeTextConsent', 'yes');
    const { calls } = installServer((call) => call.url.endsWith('/suggestion')
      ? json(200, transcription({ review: review({ suggestion_status: 'ready', suggested_text: 'Morgen fahre ich nach Basel.' }) })) : undefined);
    render(<App />);
    await recordClip(user);
    expect(await screen.findByTestId('suggestion-diff')).toHaveTextContent('Bern.');
    expect(screen.getByTestId('suggestion-diff').querySelector('mark')).toHaveTextContent('Basel.');
    expect(screen.getByTestId('result-text')).toHaveTextContent('Morgen fahre ich nach Bern.');
    expect((calls.find((c) => c.url === '/api/transcriptions')?.body as FormData).get('retain_audio')).toBe('true');
    expect(calls.filter((c) => c.url.endsWith('/suggestion'))).toHaveLength(1);
    await user.click(screen.getByRole('button', { name: 'Passt' }));
    await waitFor(() => expect(within(screen.getByTestId('quick-review')).getByText('Übernommen')).toBeInTheDocument());
    const update = JSON.parse(calls.find((c) => c.url.endsWith('/review'))?.body as string);
    expect(update).toEqual({ action: 'accept', text: 'Morgen fahre ich nach Basel.', verified_against_audio: false });
    expect(calls.some((c) => c.method === 'PATCH' && c.url === '/api/transcriptions/t1')).toBe(false);
    expect(JSON.stringify(localStorage)).not.toContain('Basel');
  });

  it('falls back to the original after a suggestion failure and supports manual retry', async () => {
    const user = userEvent.setup();
    localStorage.setItem('swissvoice.claudeTextConsent', 'yes');
    const { calls } = installServer((call) => call.url.endsWith('/suggestion')
      ? json(503, { error: { code: 'assistant_unavailable', message: 'Synthetic assistant unavailable' } }) : undefined);
    render(<App />);
    await recordClip(user);
    await screen.findByText(/Vorschlag ist momentan nicht verfügbar/);
    expect(screen.getByTestId('review-text')).toHaveTextContent('Morgen fahre ich nach Bern.');
    expect(calls.filter((c) => c.url.endsWith('/suggestion'))).toHaveLength(1);
    await user.click(screen.getByRole('button', { name: 'Vorschlag nochmals versuchen' }));
    await waitFor(() => expect(calls.filter((c) => c.url.endsWith('/suggestion'))).toHaveLength(2));
    await user.click(await screen.findByRole('button', { name: 'Passt' }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/review'))).toBe(true));
  });

  it('saves an edited text separately and defers it into the review queue', async () => {
    const user = userEvent.setup();
    const { calls } = installServer();
    render(<App />);
    await recordClip(user);
    await user.click(await screen.findByRole('button', { name: 'Ändern' }));
    const edit = screen.getByLabelText('Deinen Text ändern');
    await user.clear(edit);
    await user.type(edit, 'Mein bestätigter Text.');
    await user.click(screen.getByRole('button', { name: 'Änderung übernehmen' }));
    await waitFor(() => expect(screen.getByTestId('review-text')).toHaveTextContent('Mein bestätigter Text.'));
    expect(screen.getByTestId('result-text')).toHaveTextContent('Morgen fahre ich nach Bern.');
    await user.click(screen.getByRole('button', { name: 'Später' }));
    await waitFor(() => expect(within(screen.getByTestId('quick-review')).getByText('Für später')).toBeInTheDocument());
    await user.click(screen.getByRole('button', { name: /Noch prüfen \(/ }));
    expect(await screen.findByTestId('history-item')).toHaveTextContent('Für später');
    const updates = calls.filter((c) => c.url.endsWith('/review')).map((c) => JSON.parse(c.body as string));
    expect(updates).toEqual([
      { action: 'accept', text: 'Mein bestätigter Text.', verified_against_audio: false },
      { action: 'defer' },
    ]);
  });

  it('restores review state from history and never auto-sends old text to Claude', async () => {
    const user = userEvent.setup();
    localStorage.setItem('swissvoice.claudeTextConsent', 'yes');
    const { calls, state } = installServer();
    state.history = [recording({ transcriptions: [transcription({ review: review({
      state: 'accepted', accepted_text: 'Bereits bestätigt.',
    }) })] })];
    render(<App />);
    const item = await screen.findByTestId('history-item');
    expect(item).toHaveTextContent('Bereits bestätigt.');
    await user.click(within(item).getByRole('button', { name: 'Öffnen' }));
    expect(await screen.findByTestId('review-text')).toHaveTextContent('Bereits bestätigt.');
    expect(calls.filter((c) => c.url.endsWith('/suggestion'))).toHaveLength(0);
  });

  it('fetches retained audio with the access-token header, never in the media URL', async () => {
    const user = userEvent.setup();
    localStorage.setItem('swissvoice.accessToken', 'synthetic-test-token');
    const { state, fetchMock } = installServer((call) => call.url === '/api/recordings/r1/audio' ? json(200, {}) : undefined);
    state.history = [recording({ audio_retained: true })];
    render(<App />);
    await user.click(within(await screen.findByTestId('history-item')).getByRole('button', { name: 'Öffnen' }));
    await user.click(screen.getByRole('button', { name: 'Aufnahme anhören' }));
    expect(await screen.findByTestId('saved-audio')).toHaveAttribute('src', 'blob:fake-preview');
    const audioCall = fetchMock.mock.calls.find(([url]) => String(url).endsWith('/audio'));
    expect(audioCall?.[0]).toBe('/api/recordings/r1/audio');
    expect(new Headers((audioCall?.[1] as RequestInit).headers).get('Authorization')).toBe('Bearer synthetic-test-token');
  });

  it('ignores a late suggestion from a recording that is no longer open', async () => {
    const user = userEvent.setup();
    localStorage.setItem('swissvoice.claudeTextConsent', 'yes');
    let finish: (value: Transcription) => void = () => undefined;
    const pending = new Promise<Transcription>((resolve) => { finish = resolve; });
    vi.spyOn(api, 'suggest').mockReturnValue(pending);
    const old = recording({ id: 'old', transcriptions: [transcription({
      id: 'old-t', recording_id: 'old', text: 'Anderer Text.',
    })] });
    const state = { history: [old] };
    installFetch((call) => {
      if (call.url === '/api/transcriptions') {
        const rec = recording({ transcriptions: [transcription({ review: review() })] });
        state.history = [rec, old];
        return json(201, { recording: rec, transcription: rec.transcriptions[0] });
      }
      return base(state, call);
    });
    render(<App />);
    await screen.findByTestId('history-item');
    await recordClip(user);
    await screen.findByText(/Claude schlägt eine Korrektur vor/);
    const items = await screen.findAllByTestId('history-item');
    const oldItem = items.find((item) => item.textContent?.includes('Anderer Text.'));
    expect(oldItem).toBeDefined();
    await user.click(within(oldItem!).getByRole('button', { name: 'Öffnen' }));
    expect(screen.getByTestId('review-text')).toHaveTextContent('Anderer Text.');
    await act(async () => {
      finish(transcription({ review: review({ suggestion_status: 'ready', suggested_text: 'Unrelated late text.' }) }));
      await pending;
    });
    expect(screen.getByTestId('review-text')).toHaveTextContent('Anderer Text.');
    expect(screen.queryByText('Unrelated late text.')).not.toBeInTheDocument();
    expect(api.suggest).toHaveBeenCalledTimes(1);
  });
});