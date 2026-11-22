import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent, { type UserEvent } from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import {
  installFetch,
  installMediaMocks,
  json,
  providers,
  recording,
  transcription,
  type Call,
} from './test/mocks';
import type { RecordingItem } from './api';

const config = {
  providers,
  default_language: 'de',
  max_recording_seconds: 120,
  max_upload_bytes: 26214400,
  retain_audio: false,
};

function baseHandler(state: { history: RecordingItem[] }) {
  return (call: Call) => {
    if (call.url === '/api/providers') return json(200, config);
    if (call.url.startsWith('/api/history')) {
      return json(200, { items: state.history, total: state.history.length, limit: 50, offset: 0 });
    }
    return undefined;
  };
}

async function openAdvanced() {
  await screen.findByRole('button', { name: 'Aufnahme starten' });
  // Do not create a second userEvent instance here: its clipboard setup would
  // overwrite the test's explicit clipboard spy.
  fireEvent.click(screen.getByText('Erweitert: Anbieter, Vergleich und Ausgabe'));
}

async function recordClip(user: UserEvent) {
  await user.click(await screen.findByRole('button', { name: 'Aufnahme starten' }));
  await user.click(screen.getByRole('button', { name: 'Aufnahme stoppen' }));
  await screen.findByTestId('preview');
}

describe('App', () => {
  beforeEach(() => {
    installMediaMocks();
  });

  it('loads providers, preselects an available one and lists unavailable providers', async () => {
    installFetch(baseHandler({ history: [] }));
    render(<App />);
    await openAdvanced();
    const select = await screen.findByLabelText('Provider');
    expect(select).toHaveValue('whisper_local');
    const unavailableOption = within(select).getByRole('option', { name: /Other engine \(unavailable\)/ });
    expect(unavailableOption).toBeDisabled();
    expect(screen.getByText(/1 provider unavailable/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Transcribe' })).toBeDisabled();
  });

  it('requires consent before sending audio to a cloud provider', async () => {
    const user = userEvent.setup();
    const state = { history: [] as RecordingItem[] };
    const { calls } = installFetch((call) => {
      if (call.url === '/api/transcriptions') {
        return json(201, {
          recording: recording({ transcriptions: [transcription({ provider: 'openai', provider_label: 'OpenAI' })] }),
          transcription: transcription(),
        });
      }
      return baseHandler(state)(call);
    });
    render(<App />);
    await openAdvanced();
    await user.selectOptions(screen.getByLabelText('Provider'), 'openai');
    await recordClip(user);

    const submit = screen.getByRole('button', { name: 'Transcribe' });
    expect(screen.getByRole('note', { name: 'Cloud transcription notice' })).toHaveTextContent('OpenAI');
    expect(submit).toBeDisabled();
    expect(calls.some((c) => c.url === '/api/transcriptions')).toBe(false);

    await user.click(screen.getByRole('checkbox', { name: /I agree to send my recordings to OpenAI/ }));
    expect(submit).toBeEnabled();
    await user.click(submit);
    expect(await screen.findByTestId('result-text')).toBeInTheDocument();
    expect(window.localStorage.getItem('swissvoice.cloudConsent')).toBe('yes');
  });

  it('transcribes with the selected provider, displays the result and copies it', async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
    const state = { history: [] as RecordingItem[] };
    const { calls } = installFetch((call) => {
      if (call.url === '/api/transcriptions') {
        const rec = recording();
        state.history = [rec];
        return json(201, { recording: rec, transcription: rec.transcriptions[0] });
      }
      return baseHandler(state)(call);
    });
    render(<App />);
    await openAdvanced();
    await user.selectOptions(await screen.findByLabelText('Provider'), 'whisper_local');
    await user.click(screen.getByRole('radio', { name: 'Swiss German (dialect)' }));
    await recordClip(user);
    await user.click(screen.getByRole('button', { name: 'Transcribe' }));

    const results = await screen.findByTestId('results');
    expect(within(results).getByTestId('result-text')).toHaveTextContent('Morgen fahre ich nach Bern.');
    expect(within(results).getByText('1.53 s')).toBeInTheDocument();

    const upload = calls.find((c) => c.url === '/api/transcriptions');
    const form = upload?.body as FormData;
    expect(form.get('provider')).toBe('whisper_local');
    expect(form.get('output_style')).toBe('swiss_german');
    expect(form.get('source')).toBe('microphone');
    expect((form.get('audio') as File).name).toBe('recording.webm');

    await user.click(within(results).getByRole('button', { name: 'Copy' }));
    expect(writeText).toHaveBeenCalledWith('Morgen fahre ich nach Bern.');
    expect(await within(results).findByRole('button', { name: 'Copied ✓' })).toBeInTheDocument();

    // History refreshed after the transcription.
    expect(await screen.findByTestId('history-item')).toHaveTextContent('Morgen fahre ich nach Bern.');
  });

  it('shows the server error when an upload fails', async () => {
    const user = userEvent.setup();
    installFetch((call) => {
      if (call.url === '/api/transcriptions') {
        return json(413, {
          error: { code: 'upload_too_large', message: 'The audio file exceeds the maximum size of 25 MB.' },
        });
      }
      return baseHandler({ history: [] })(call);
    });
    render(<App />);
    await openAdvanced();
    await user.selectOptions(await screen.findByLabelText('Provider'), 'whisper_local');
    await recordClip(user);
    await user.click(screen.getByRole('button', { name: 'Transcribe' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('exceeds the maximum size of 25 MB');
    expect(screen.queryByTestId('results')).not.toBeInTheDocument();
  });

  it('shows a network error when the server is unreachable', async () => {
    const user = userEvent.setup();
    installFetch((call) => {
      if (call.url === '/api/transcriptions') throw new TypeError('Failed to fetch');
      return baseHandler({ history: [] })(call);
    });
    render(<App />);
    await openAdvanced();
    await user.selectOptions(await screen.findByLabelText('Provider'), 'whisper_local');
    await recordClip(user);
    await user.click(screen.getByRole('button', { name: 'Transcribe' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('could not be reached');
  });

  it('saves a corrected reference and shows the resulting WER', async () => {
    const user = userEvent.setup();
    const corrected = recording({
      audio_retained: true,
      reference_standard_german: 'Morgen fahre ich nach Basel.',
      transcriptions: [
        transcription({
          evaluation: {
            reference_style: 'standard_german',
            style_basis: 'requested',
            wer: 0.2,
            cer: 0.1,
            word_errors: 1,
            reference_words: 5,
          },
        }),
      ],
    });
    const { calls } = installFetch((call) => {
      if (call.url === '/api/transcriptions') {
        return json(201, { recording: recording({ audio_retained: true }), transcription: transcription() });
      }
      if (call.url === '/api/transcriptions/t1' && call.method === 'PATCH') return json(200, transcription());
      if (call.url === '/api/recordings/r1') return json(200, corrected);
      return baseHandler({ history: [] })(call);
    });
    render(<App />);
    await openAdvanced();
    await user.selectOptions(await screen.findByLabelText('Provider'), 'whisper_local');
    await recordClip(user);
    await user.click(screen.getByRole('button', { name: 'Transcribe' }));

    const input = await screen.findByTestId('reference-input');
    expect(input).toHaveValue('Morgen fahre ich nach Bern.');
    await user.clear(input);
    await user.type(input, 'Morgen fahre ich nach Basel.');
    await user.click(screen.getByRole('button', { name: 'Save correction' }));

    expect(await screen.findByText('Correction saved as reference.')).toBeInTheDocument();
    const patch = calls.find((c) => c.method === 'PATCH');
    expect(JSON.parse(patch?.body as string)).toEqual({
      reference_text: 'Morgen fahre ich nach Basel.',
      reference_style: 'standard_german',
    });
    const evaluation = screen.getByTestId('evaluation');
    expect(evaluation).toHaveTextContent('WER 20.0 %');
    expect(evaluation).toHaveTextContent('output style not yet checked');
    // Raw provider output remains unchanged.
    expect(screen.getByTestId('result-text')).toHaveTextContent('Morgen fahre ich nach Bern.');
  });

  it('labels the actual output style', async () => {
    const user = userEvent.setup();
    const { calls } = installFetch((call) => {
      if (call.url === '/api/transcriptions') return json(201, { recording: recording(), transcription: transcription() });
      if (call.method === 'PATCH') return json(200, transcription({ observed_style: 'swiss_german' }));
      if (call.url === '/api/recordings/r1') {
        return json(200, recording({ transcriptions: [transcription({ observed_style: 'swiss_german' })] }));
      }
      return baseHandler({ history: [] })(call);
    });
    render(<App />);
    await openAdvanced();
    await user.selectOptions(await screen.findByLabelText('Provider'), 'whisper_local');
    await recordClip(user);
    await user.click(screen.getByRole('button', { name: 'Transcribe' }));
    const select = await screen.findByLabelText(/Actual output style of/);
    await user.selectOptions(select, 'swiss_german');
    await waitFor(() => expect(select).toHaveValue('swiss_german'));
    const patch = calls.find((c) => c.method === 'PATCH');
    expect(JSON.parse(patch?.body as string)).toEqual({ observed_style: 'swiss_german' });
  });

  it('compares two providers on the same recording, including a partial failure', async () => {
    const user = userEvent.setup();
    const comparison = recording({
      transcriptions: [
        transcription({ id: 'a', comparison_id: 'c1' }),
        transcription({
          id: 'b',
          comparison_id: 'c1',
          provider: 'openai',
          provider_label: 'OpenAI gpt-4o-transcribe',
          status: 'failed',
          text: null,
          error: { code: 'provider_rate_limited', message: 'OpenAI rate limit or quota exceeded.' },
        }),
      ],
    });
    const { calls } = installFetch((call) => {
      if (call.url === '/api/comparisons') {
        return json(201, { comparison_id: 'c1', outcome: 'partial', recording: comparison, results: comparison.transcriptions });
      }
      return baseHandler({ history: [] })(call);
    });
    render(<App />);
    await openAdvanced();
    await user.click(await screen.findByRole('radio', { name: 'Compare' }));
    expect(screen.getByLabelText('Provider A')).toHaveValue('whisper_local');
    expect(screen.getByLabelText('Provider B')).toHaveValue('openai');
    await user.click(screen.getByRole('checkbox', { name: /I agree/ }));
    await recordClip(user);
    await user.click(screen.getByRole('button', { name: 'Compare' }));

    const cards = await screen.findAllByTestId('result-card');
    expect(cards).toHaveLength(2);
    expect(cards[0]).toHaveTextContent('Morgen fahre ich nach Bern.');
    expect(cards[1]).toHaveTextContent('OpenAI rate limit or quota exceeded.');
    expect(screen.getByText(/Partial: one provider failed/)).toBeInTheDocument();

    const form = calls.find((c) => c.url === '/api/comparisons')?.body as FormData;
    expect(form.getAll('providers')).toEqual(['whisper_local', 'openai']);
  });

  it('shows per-provider errors when every provider fails', async () => {
    const user = userEvent.setup();
    installFetch((call) => {
      if (call.url === '/api/comparisons') {
        return json(502, {
          error: {
            code: 'all_providers_failed',
            message: 'None of the selected providers could transcribe the recording.',
            details: {
              results: [
                { provider_label: 'OpenAI', error: { message: 'Key rejected.' } },
                { provider_label: 'Whisper', error: { message: 'Timed out.' } },
              ],
            },
          },
        });
      }
      return baseHandler({ history: [] })(call);
    });
    render(<App />);
    await openAdvanced();
    await user.click(await screen.findByRole('radio', { name: 'Compare' }));
    await user.click(screen.getByRole('checkbox', { name: /I agree/ }));
    await recordClip(user);
    await user.click(screen.getByRole('button', { name: 'Compare' }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Key rejected.');
    expect(alert).toHaveTextContent('Timed out.');
  });

  it('deletes a history entry after confirmation', async () => {
    const user = userEvent.setup();
    const state = { history: [recording({ reference_standard_german: 'Referenz' })] };
    const { calls } = installFetch((call) => {
      if (call.url === '/api/recordings/r1' && call.method === 'DELETE') {
        state.history = [];
        return { status: 204 };
      }
      return baseHandler(state)(call);
    });
    render(<App />);
    await openAdvanced();
    const item = await screen.findByTestId('history-item');
    expect(item).toHaveTextContent('Geprüfte Referenz: Referenz');
    await user.click(within(item).getByRole('button', { name: /Aufnahme vom .* löschen/ }));
    expect(calls.some((c) => c.method === 'DELETE')).toBe(false);
    await user.click(within(item).getByRole('button', { name: 'Endgültig löschen' }));
    await waitFor(() => expect(screen.queryByTestId('history-item')).not.toBeInTheDocument());
    expect(calls.filter((c) => c.method === 'DELETE')).toHaveLength(1);
    expect(screen.getByText(/Noch keine Transkripte/)).toBeInTheDocument();
  });

  it('asks for an access token when the server requires one', async () => {
    const user = userEvent.setup();
    let authorized = false;
    const { fetchMock } = installFetch((call) => {
      if (!authorized) return json(401, { error: { code: 'unauthorized', message: 'A valid access token is required.' } });
      return baseHandler({ history: [] })(call);
    });
    render(<App />);
    const input = await screen.findByLabelText('Access token');
    authorized = true;
    await user.type(input, 'secret-token');
    await user.click(screen.getByRole('button', { name: 'Weiter' }));
    expect(await screen.findByLabelText('Provider')).toBeInTheDocument();
    const lastInit = fetchMock.mock.calls.at(-1)?.[1] as RequestInit;
    expect(new Headers(lastInit.headers).get('Authorization')).toBe('Bearer secret-token');
  });
});