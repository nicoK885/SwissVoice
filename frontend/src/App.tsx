import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  api,
  ApiError,
  getAccessToken,
  setAccessToken,
  type OutputStyle,
  type Provider,
  type ProvidersResponse,
  type RecordingItem,
} from './api';
import { useRecorder } from './recorder/useRecorder';
import { RecorderPanel } from './components/RecorderPanel';
import { ProviderControls, type Mode } from './components/ProviderControls';
import { CloudNotice } from './components/CloudNotice';
import { ResultView } from './components/ResultView';
import { HistoryList } from './components/HistoryList';

const CONSENT_KEY = 'swissvoice.cloudConsent';
const DEFAULT_MAX_SECONDS = 120;

function readConsent(): boolean {
  try {
    return window.localStorage.getItem(CONSENT_KEY) === 'yes';
  } catch {
    return false;
  }
}

function pickDefaults(providers: Provider[]): [string, string] {
  const available = providers.filter((p) => p.available);
  const order = (p: Provider) => (p.kind === 'fixture' ? 2 : 0);
  const sorted = [...available].sort((a, b) => order(a) - order(b));
  return [sorted[0]?.id ?? '', sorted[1]?.id ?? ''];
}

function TokenPrompt({ onSubmit }: { onSubmit: (token: string) => void }) {
  const [value, setValue] = useState(getAccessToken());
  return (
    <form
      className="card token-prompt"
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit(value.trim());
      }}
    >
      <h2>Access token required</h2>
      <p className="muted">This SwissVoice server is protected. Enter the access token configured on the server.</p>
      <div className="field">
        <label className="field__label" htmlFor="access-token">
          Access token
        </label>
        <input
          id="access-token"
          type="password"
          autoComplete="current-password"
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
      </div>
      <button type="submit" className="button button--primary">
        Continue
      </button>
    </form>
  );
}

export default function App() {
  const [config, setConfig] = useState<ProvidersResponse | null>(null);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [needsToken, setNeedsToken] = useState(false);

  const [mode, setMode] = useState<Mode>('single');
  const [providerA, setProviderA] = useState('');
  const [providerB, setProviderB] = useState('');
  const [outputStyle, setOutputStyle] = useState<OutputStyle>('standard_german');
  const [contextHint, setContextHint] = useState('');
  const [consent, setConsent] = useState(readConsent);

  const [submitting, setSubmitting] = useState(false);
  const submittingRef = useRef(false);
  const [submitError, setSubmitError] = useState<ApiError | null>(null);
  const [result, setResult] = useState<{ recording: RecordingItem; outcome?: 'complete' | 'partial' } | null>(null);

  const [history, setHistory] = useState<RecordingItem[]>([]);
  const [historyTotal, setHistoryTotal] = useState(0);
  const [historyLoading, setHistoryLoading] = useState(false);

  const maxSeconds = config?.max_recording_seconds ?? DEFAULT_MAX_SECONDS;
  const recorder = useRecorder(maxSeconds);

  const handleAuthError = useCallback((error: unknown) => {
    if (error instanceof ApiError && error.status === 401) {
      setNeedsToken(true);
      return true;
    }
    return false;
  }, []);

  const refreshHistory = useCallback(async () => {
    setHistoryLoading(true);
    try {
      const page = await api.history();
      setHistory(page.items);
      setHistoryTotal(page.total);
    } catch (error) {
      handleAuthError(error);
    } finally {
      setHistoryLoading(false);
    }
  }, [handleAuthError]);

  const applyConfig = useCallback(
    (response: ProvidersResponse) => {
      setLoadError(null);
      setConfig(response);
      setNeedsToken(false);
      const [a, b] = pickDefaults(response.providers);
      setProviderA((current) => current || a);
      setProviderB((current) => current || b);
      void refreshHistory();
    },
    [refreshHistory],
  );

  const handleLoadFailure = useCallback(
    (error: unknown) => {
      if (!handleAuthError(error)) {
        setLoadError(error instanceof ApiError ? error : new ApiError(0, 'unknown', 'Failed to load.'));
      }
    },
    [handleAuthError],
  );

  const loadConfig = useCallback(() => {
    api.providers().then(applyConfig, handleLoadFailure);
  }, [applyConfig, handleLoadFailure]);

  useEffect(() => {
    let active = true;
    api.providers().then(
      (response) => active && applyConfig(response),
      (error: unknown) => active && handleLoadFailure(error),
    );
    return () => {
      active = false;
    };
  }, [applyConfig, handleLoadFailure]);

  const providers = useMemo(() => config?.providers ?? [], [config]);
  const selectedIds = mode === 'compare' ? [providerA, providerB] : [providerA];
  const selected = providers.filter((p) => selectedIds.includes(p.id));
  const cloudSelected = selected.filter((p) => p.kind === 'cloud');
  const audio = recorder.state.status === 'recorded' ? recorder.state.audio : null;

  let blocker: string | null = null;
  if (!audio) blocker = 'Record or upload audio first.';
  else if (!providerA || (mode === 'compare' && (!providerB || providerA === providerB)))
    blocker = mode === 'compare' ? 'Select two different providers.' : 'Select a provider.';
  else if (selected.some((p) => !p.available)) blocker = 'A selected provider is unavailable.';
  else if (cloudSelected.length > 0 && !consent) blocker = 'Confirm the cloud transcription notice first.';

  function updateConsent(value: boolean) {
    setConsent(value);
    try {
      window.localStorage.setItem(CONSENT_KEY, value ? 'yes' : 'no');
    } catch {
      // Consent then lasts for this page only.
    }
  }

  async function submit() {
    if (!audio || blocker || submittingRef.current) return;
    submittingRef.current = true;
    setSubmitting(true);
    setSubmitError(null);
    const options = {
      audio: audio.blob,
      filename: audio.filename,
      outputStyle,
      contextHint,
      source: audio.source,
    };
    try {
      if (mode === 'compare') {
        const response = await api.compare([providerA, providerB], options);
        setResult({ recording: response.recording, outcome: response.outcome });
      } else {
        const response = await api.transcribe(providerA, options);
        setResult({ recording: response.recording });
      }
      void refreshHistory();
    } catch (error) {
      if (!handleAuthError(error)) {
        setSubmitError(error instanceof ApiError ? error : new ApiError(0, 'unknown', 'Transcription failed.'));
      }
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  }

  async function deleteRecording(item: RecordingItem) {
    try {
      await api.deleteRecording(item.id);
      if (result?.recording.id === item.id) setResult(null);
      await refreshHistory();
    } catch (error) {
      if (!handleAuthError(error)) {
        setSubmitError(error instanceof ApiError ? error : new ApiError(0, 'unknown', 'Delete failed.'));
      }
    }
  }

  const failedResults =
    submitError?.code === 'all_providers_failed'
      ? (submitError.details.results as { provider_label: string; error: { message: string } }[] | undefined)
      : undefined;

  return (
    <div className="app">
      <header className="app__header">
        <div className="brand">
          <img src="/icons/icon.svg" alt="" width="32" height="32" />
          <div>
            <h1>SwissVoice</h1>
            <p className="muted small">Swiss German speech recognition · V0.1</p>
          </div>
        </div>
      </header>

      <main className="app__main">
        {needsToken ? (
          <TokenPrompt
            onSubmit={(token) => {
              setAccessToken(token);
              loadConfig();
            }}
          />
        ) : loadError ? (
          <div className="card">
            <p className="alert alert--error" role="alert">
              {loadError.message}
            </p>
            <button type="button" className="button" onClick={loadConfig}>
              Retry
            </button>
          </div>
        ) : (
          <>
            <section className="card capture">
              <div className="capture__layout">
                <RecorderPanel recorder={recorder} maxSeconds={maxSeconds} disabled={submitting} />
                <ProviderControls
                  providers={providers}
                  mode={mode}
                  onModeChange={setMode}
                  providerA={providerA}
                  providerB={providerB}
                  onProviderA={setProviderA}
                  onProviderB={setProviderB}
                  outputStyle={outputStyle}
                  onOutputStyle={setOutputStyle}
                  contextHint={contextHint}
                  onContextHint={setContextHint}
                  disabled={submitting}
                />
              </div>
              <CloudNotice cloudProviders={cloudSelected} consented={consent} onConsent={updateConsent} />
              <div className="submit">
                <button
                  type="button"
                  className="button button--primary button--large"
                  onClick={() => void submit()}
                  disabled={!!blocker || submitting}
                  aria-describedby="submit-hint"
                >
                  {submitting ? (
                    <>
                      <span className="spinner" aria-hidden="true" /> Transcribing…
                    </>
                  ) : mode === 'compare' ? (
                    'Compare'
                  ) : (
                    'Transcribe'
                  )}
                </button>
                <p id="submit-hint" className="muted small" aria-live="polite">
                  {submitting ? 'This can take a while for local models.' : blocker ?? ''}
                </p>
              </div>
              {submitError && (
                <div className="alert alert--error" role="alert">
                  <p>{submitError.message}</p>
                  {failedResults && (
                    <ul>
                      {failedResults.map((r) => (
                        <li key={r.provider_label}>
                          {r.provider_label}: {r.error.message}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </section>

            {result && (
              <ResultView
                key={result.recording.id}
                recording={result.recording}
                outcome={result.outcome}
                onChange={(recording) => {
                  setResult((current) => (current ? { ...current, recording } : current));
                  void refreshHistory();
                }}
              />
            )}

            <HistoryList
              items={history}
              total={historyTotal}
              loading={historyLoading}
              onOpen={(recording) => {
                setResult({ recording });
                window.scrollTo({ top: 0, behavior: 'smooth' });
              }}
              onDelete={deleteRecording}
            />
          </>
        )}
      </main>

      <footer className="app__footer muted small">
        Recordings are processed by your own SwissVoice server.
        {config?.retain_audio ? ' Audio is retained on the server.' : ' Audio is deleted after transcription.'}
      </footer>
    </div>
  );
}
