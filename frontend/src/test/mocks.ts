import { vi } from 'vitest';
import type { Provider, RecordingItem, Transcription } from '../api';

// --- Media mocks -------------------------------------------------------------

export class FakeMediaRecorder {
  static instances: FakeMediaRecorder[] = [];
  static supported = new Set(['audio/webm;codecs=opus']);
  static isTypeSupported = (type: string) => FakeMediaRecorder.supported.has(type);

  state: 'inactive' | 'recording' = 'inactive';
  mimeType: string;
  ondataavailable: ((event: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  onerror: (() => void) | null = null;
  readonly stream: MediaStream;

  constructor(stream: MediaStream, options?: { mimeType?: string }) {
    this.stream = stream;
    this.mimeType = options?.mimeType ?? '';
    FakeMediaRecorder.instances.push(this);
  }

  start() {
    this.state = 'recording';
  }

  stop() {
    this.state = 'inactive';
    this.ondataavailable?.({ data: new Blob(['fake-audio-bytes'], { type: this.mimeType }) });
    this.onstop?.();
  }
}

export interface MediaMocks {
  getUserMedia: ReturnType<typeof vi.fn>;
  trackStop: ReturnType<typeof vi.fn>;
}

export function installMediaMocks(options: { deny?: string } = {}): MediaMocks {
  FakeMediaRecorder.instances = [];
  FakeMediaRecorder.supported = new Set(['audio/webm;codecs=opus']);
  const trackStop = vi.fn();
  const stream = { getTracks: () => [{ stop: trackStop }] } as unknown as MediaStream;
  const getUserMedia = vi.fn(() =>
    options.deny ? Promise.reject(new DOMException('denied', options.deny)) : Promise.resolve(stream),
  );
  Object.defineProperty(navigator, 'mediaDevices', {
    configurable: true,
    value: { getUserMedia },
  });
  vi.stubGlobal('MediaRecorder', FakeMediaRecorder);
  Object.defineProperty(window, 'isSecureContext', { configurable: true, value: true });
  URL.createObjectURL = vi.fn(() => 'blob:fake-preview');
  URL.revokeObjectURL = vi.fn();
  return { getUserMedia, trackStop };
}

// --- API fixtures ---------------------------------------------------------------

export const providers: Provider[] = [
  {
    id: 'openai',
    label: 'OpenAI gpt-4o-transcribe',
    kind: 'cloud',
    model: 'gpt-4o-transcribe',
    available: true,
    unavailable_reason: null,
    unavailable_detail: null,
    supports_context_hint: true,
    data_processor: 'OpenAI',
  },
  {
    id: 'whisper_local',
    label: 'Local Whisper (small)',
    kind: 'local',
    model: 'faster-whisper/small',
    available: true,
    unavailable_reason: null,
    unavailable_detail: null,
    supports_context_hint: true,
    data_processor: null,
  },
  {
    id: 'other',
    label: 'Other engine',
    kind: 'local',
    model: 'x',
    available: false,
    unavailable_reason: 'model_not_installed',
    unavailable_detail: 'Run: uv run swissvoice download-model small',
    supports_context_hint: false,
    data_processor: null,
  },
];

export function transcription(overrides: Partial<Transcription> = {}): Transcription {
  return {
    id: 't1',
    recording_id: 'r1',
    comparison_id: null,
    created_at: '2026-10-28T10:00:00Z',
    provider: 'whisper_local',
    provider_label: 'Local Whisper (small)',
    model: 'faster-whisper/small',
    status: 'succeeded',
    text: 'Morgen fahre ich nach Bern.',
    requested_style: 'standard_german',
    observed_style: 'unknown',
    language: 'de',
    detected_language: 'de',
    context_hint: null,
    processing_ms: 1530,
    real_time_factor: 0.51,
    error: null,
    evaluation: null,
    ...overrides,
  };
}

export function recording(overrides: Partial<RecordingItem> = {}): RecordingItem {
  return {
    id: 'r1',
    created_at: '2026-10-28T10:00:00Z',
    source: 'microphone',
    content_type: 'audio/webm',
    size_bytes: 1234,
    duration_seconds: 3,
    audio_retained: false,
    reference_standard_german: null,
    reference_swiss_german: null,
    reference_updated_at: null,
    transcriptions: [transcription()],
    ...overrides,
  };
}

// --- fetch mock -------------------------------------------------------------------

export interface Call {
  method: string;
  url: string;
  body: BodyInit | null | undefined;
}

type Handler = (call: Call) => { status?: number; body?: unknown } | undefined;

export function json(status: number, body: unknown) {
  return { status, body };
}

export function installFetch(handler: Handler) {
  const calls: Call[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const call = { method: (init.method ?? 'GET').toUpperCase(), url: String(input), body: init.body };
    calls.push(call);
    const result = handler(call) ?? { status: 404, body: { error: { code: 'not_found', message: 'Not found' } } };
    const status = result.status ?? 200;
    return new Response(status === 204 ? null : JSON.stringify(result.body ?? {}), {
      status,
      headers: { 'Content-Type': 'application/json' },
    });
  });
  vi.stubGlobal('fetch', fetchMock);
  return { calls, fetchMock };
}
