// Typed client for the SwissVoice REST API. Requests always go to the same origin
// (/api); the backend holds all provider credentials.

export type OutputStyle = 'standard_german' | 'swiss_german';
export type ObservedStyle = 'unknown' | 'standard_german' | 'swiss_german' | 'mixed';
export type ProviderKind = 'cloud' | 'local' | 'fixture';

export interface Provider {
  id: string;
  label: string;
  kind: ProviderKind;
  model: string;
  available: boolean;
  unavailable_reason: string | null;
  unavailable_detail: string | null;
  supports_context_hint: boolean;
  data_processor: string | null;
}

export interface ProvidersResponse {
  providers: Provider[];
  default_language: string;
  max_recording_seconds: number;
  max_upload_bytes: number;
  retain_audio: boolean;
}

export interface Evaluation {
  reference_style: OutputStyle;
  style_basis: 'observed' | 'requested';
  wer: number | null;
  cer: number | null;
  word_errors: number;
  reference_words: number;
}

export interface Review {
  state: 'pending' | 'accepted' | 'deferred';
  accepted_text: string | null;
  suggested_text: string | null;
  suggestion_status: 'not_requested' | 'ready' | 'failed';
  suggestion_error: string | null;
  verified_against_audio: boolean;
  reference_style?: OutputStyle | null;
  updated_at: string;
}

export interface AssistantStatus {
  available: boolean;
  label: string;
  reason: string | null;
  kind: 'subscription';
  text_only: true;
}

export interface Transcription {
  id: string;
  recording_id: string;
  comparison_id: string | null;
  created_at: string;
  provider: string;
  provider_label: string;
  model: string;
  status: 'succeeded' | 'failed';
  text: string | null;
  requested_style: OutputStyle;
  observed_style: ObservedStyle;
  language: string | null;
  detected_language: string | null;
  context_hint: string | null;
  processing_ms: number | null;
  real_time_factor: number | null;
  error: { code: string; message: string } | null;
  evaluation: Evaluation | null;
  review?: Review | null;
}

export interface RecordingItem {
  id: string;
  created_at: string;
  source: 'microphone' | 'upload';
  content_type: string;
  size_bytes: number;
  duration_seconds: number;
  audio_retained: boolean;
  reference_standard_german: string | null;
  reference_swiss_german: string | null;
  reference_updated_at: string | null;
  transcriptions: Transcription[];
}

export interface HistoryResponse {
  items: RecordingItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface TranscribeOptions {
  audio: Blob;
  filename: string;
  outputStyle: OutputStyle;
  contextHint?: string;
  source: 'microphone' | 'upload';
  retainAudio?: boolean;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(status: number, code: string, message: string, details: Record<string, unknown> = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

const TOKEN_KEY = 'swissvoice.accessToken';

export function getAccessToken(): string {
  try {
    return window.localStorage.getItem(TOKEN_KEY) ?? '';
  } catch {
    return '';
  }
}

export function setAccessToken(token: string): void {
  try {
    if (token) window.localStorage.setItem(TOKEN_KEY, token);
    else window.localStorage.removeItem(TOKEN_KEY);
  } catch {
    // Storage may be unavailable (private mode); the token then lasts for this page only.
  }
}

async function request<T>(path: string, init: RequestInit = {}, asBlob = false): Promise<T> {
  const headers = new Headers(init.headers);
  const token = getAccessToken();
  if (token) headers.set('Authorization', `Bearer ${token}`);

  let response: Response;
  try {
    response = await fetch(path, { ...init, headers });
  } catch {
    throw new ApiError(0, 'network_error', 'The SwissVoice server could not be reached.');
  }
  if (response.status === 204) return undefined as T;
  if (response.ok && asBlob) return (await response.blob()) as T;

  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    // Non-JSON body (e.g. proxy error page).
  }
  if (!response.ok) {
    const error = (body as { error?: { code?: string; message?: string; details?: Record<string, unknown> } })
      ?.error;
    throw new ApiError(
      response.status,
      error?.code ?? 'http_error',
      error?.message ?? `Request failed (HTTP ${response.status}).`,
      error?.details ?? {},
    );
  }
  return body as T;
}

function audioForm(options: TranscribeOptions): FormData {
  const form = new FormData();
  form.append('audio', options.audio, options.filename);
  form.append('output_style', options.outputStyle);
  form.append('source', options.source);
  if (options.retainAudio !== undefined) form.append('retain_audio', String(options.retainAudio));
  if (options.contextHint?.trim()) form.append('context_hint', options.contextHint.trim());
  return form;
}

export const api = {
  health: () => request<{ status: string; version: string; auth_required: boolean }>('/api/health'),

  providers: () => request<ProvidersResponse>('/api/providers'),

  assistant: () => request<AssistantStatus>('/api/assistant'),

  transcribe: (provider: string, options: TranscribeOptions) => {
    const form = audioForm(options);
    form.append('provider', provider);
    return request<{ recording: RecordingItem; transcription: Transcription }>('/api/transcriptions', {
      method: 'POST',
      body: form,
    });
  },

  compare: (providers: string[], options: TranscribeOptions) => {
    const form = audioForm(options);
    for (const provider of providers) form.append('providers', provider);
    return request<{
      comparison_id: string;
      outcome: 'complete' | 'partial';
      recording: RecordingItem;
      results: Transcription[];
    }>('/api/comparisons', { method: 'POST', body: form });
  },

  history: (limit = 50) => request<HistoryResponse>(`/api/history?limit=${limit}`),

  recording: (id: string) => request<RecordingItem>(`/api/recordings/${encodeURIComponent(id)}`),

  updateTranscription: (
    id: string,
    update: { reference_text?: string; reference_style?: OutputStyle; observed_style?: ObservedStyle },
  ) =>
    request<Transcription>(`/api/transcriptions/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(update),
    }),

  updateReview: (
    id: string,
    update: {
      action: 'accept' | 'defer' | 'reset';
      text?: string;
      verified_against_audio?: boolean;
      reference_style?: OutputStyle;
    },
  ) =>
    request<Transcription>(`/api/transcriptions/${encodeURIComponent(id)}/review`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(update),
    }),

  suggest: (id: string) =>
    request<Transcription>(`/api/transcriptions/${encodeURIComponent(id)}/suggestion`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ consent: true }),
    }),

  recordingAudio: (id: string) =>
    request<Blob>(`/api/recordings/${encodeURIComponent(id)}/audio`, {}, true),

  deleteRecording: (id: string) =>
    request<void>(`/api/recordings/${encodeURIComponent(id)}`, { method: 'DELETE' }),
};
