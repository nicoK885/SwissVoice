import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  api, ApiError, getAccessToken, setAccessToken,
  type AssistantStatus, type OutputStyle, type Provider,
  type ProvidersResponse, type RecordingItem, type Transcription,
} from './api';
import type { RecordedAudio } from './recorder/recorderState';
import { useRecorder } from './recorder/useRecorder';
import { RecorderPanel } from './components/RecorderPanel';
import { ProviderControls, type Mode } from './components/ProviderControls';
import { CloudNotice } from './components/CloudNotice';
import { ResultView } from './components/ResultView';
import { QuickReview } from './components/QuickReview';
import { HistoryList } from './components/HistoryList';

const CONSENT_KEY = 'swissvoice.cloudConsent';
const RETENTION_KEY = 'swissvoice.retainAudio';
const ASSISTANT_KEY = 'swissvoice.claudeTextConsent';
const DEFAULT_MAX_SECONDS = 120;

function readPreference(key: string): boolean {
  try { return window.localStorage.getItem(key) === 'yes'; }
  catch { return false; }
}
function savePreference(key: string, value: boolean) {
  try { window.localStorage.setItem(key, value ? 'yes' : 'no'); }
  catch { /* Preferences then last for this page only. */ }
}
function pickDefaults(providers: Provider[]): [string, string] {
  const rank = (p: Provider) => p.kind === 'local' ? 0 : p.kind === 'fixture' ? 1 : 2;
  const available = providers.filter((p) => p.available).sort((a, b) => rank(a) - rank(b));
  return [available[0]?.id ?? '', available[1]?.id ?? ''];
}
function asApiError(error: unknown, message: string): ApiError {
  return error instanceof ApiError ? error : new ApiError(0, 'unknown', message);
}

function TokenPrompt({ onSubmit }: { onSubmit: (token: string) => void }) {
  const [value, setValue] = useState(getAccessToken());
  return (
    <form className="card token-prompt" onSubmit={(event) => {
      event.preventDefault();
      onSubmit(value.trim());
    }}>
      <h2>Zugang zum PC</h2>
      <p className="muted">Gib den Zugriffsschlüssel deines SwissVoice-Servers ein.</p>
      <div className="field">
        <label className="field__label" htmlFor="access-token">Access token</label>
        <input id="access-token" type="password" autoComplete="current-password"
          value={value} onChange={(e) => setValue(e.target.value)} />
      </div>
      <button type="submit" className="button button--primary">Weiter</button>
    </form>
  );
}

export default function App() {
  const [config, setConfig] = useState<ProvidersResponse | null>(null);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [needsToken, setNeedsToken] = useState(false);
  const [assistant, setAssistant] = useState<AssistantStatus | null>(null);
  const [advanced, setAdvanced] = useState(false);
  const [mode, setMode] = useState<Mode>('single');
  const [providerA, setProviderA] = useState('');
  const [providerB, setProviderB] = useState('');
  const [outputStyle, setOutputStyle] = useState<OutputStyle>('standard_german');
  const [contextHint, setContextHint] = useState('');
  const [consent, setConsent] = useState(() => readPreference(CONSENT_KEY));
  const [retainAudio, setRetainAudio] = useState(() => readPreference(RETENTION_KEY));
  const [assistantConsent, setAssistantConsent] = useState(() => readPreference(ASSISTANT_KEY));
  const [submitting, setSubmitting] = useState(false);
  const submittingRef = useRef(false);
  const attemptedAudio = useRef(new WeakSet<Blob>());
  const [suggestionAttempts] = useState(() => new Set<string>());
  const [processedBlob, setProcessedBlob] = useState<Blob | null>(null);
  const processedRecording = useRef<{ blob: Blob; id: string } | null>(null);
  const discardedAudio = useRef(new WeakSet<Blob>());
  const [discarding, setDiscarding] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const deletingRef = useRef(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<ApiError | null>(null);
  const [result, setResult] = useState<{
    recording: RecordingItem; outcome?: 'complete' | 'partial'; fresh?: boolean;
  } | null>(null);
  const [history, setHistory] = useState<RecordingItem[]>([]);
  const [historyTotal, setHistoryTotal] = useState(0);
  const [historyLoading, setHistoryLoading] = useState(false);
  const historyRequest = useRef(0);
  const automaticSubmitRef = useRef<(clip: RecordedAudio) => void>(() => undefined);
  const maxSeconds = config?.max_recording_seconds ?? DEFAULT_MAX_SECONDS;
  const recorder = useRecorder(maxSeconds, (clip) => automaticSubmitRef.current(clip));

  const handleAuthError = useCallback((error: unknown) => {
    if (error instanceof ApiError && error.status === 401) {
      setNeedsToken(true);
      return true;
    }
    return false;
  }, []);

  const refreshHistory = useCallback(async () => {
    const requestId = ++historyRequest.current;
    setHistoryLoading(true);
    try {
      const page = await api.history();
      if (requestId !== historyRequest.current) return;
      setHistory(page.items);
      setHistoryTotal(page.total);
    } catch (error) {
      handleAuthError(error);
    } finally {
      if (requestId === historyRequest.current) setHistoryLoading(false);
    }
  }, [handleAuthError]);

  const applyConfig = useCallback((response: ProvidersResponse) => {
    setLoadError(null);
    setConfig(response);
    setNeedsToken(false);
    const [a, b] = pickDefaults(response.providers);
    setProviderA((current) => current || a);
    setProviderB((current) => current || b);
    void refreshHistory();
    void api.assistant().then(setAssistant, () => setAssistant(null));
  }, [refreshHistory]);
  const handleLoadFailure = useCallback((error: unknown) => {
    if (!handleAuthError(error)) setLoadError(asApiError(error, 'Verbindung zum PC fehlgeschlagen.'));
  }, [handleAuthError]);
  const loadConfig = useCallback(() => {
    void api.providers().then(applyConfig, handleLoadFailure);
  }, [applyConfig, handleLoadFailure]);

  useEffect(() => {
    let active = true;
    void api.providers().then(
      (response) => active && applyConfig(response),
      (error: unknown) => active && handleLoadFailure(error),
    );
    return () => { active = false; };
  }, [applyConfig, handleLoadFailure]);

  const providers = useMemo(() => config?.providers ?? [], [config]);
  const localProvider = providers.find((p) => p.available && p.kind === 'local')
    ?? providers.find((p) => p.available && p.kind === 'fixture');
  const selectedIds = advanced ? (mode === 'compare' ? [providerA, providerB] : [providerA])
    : [localProvider?.id ?? ''];
  const selected = providers.filter((p) => selectedIds.includes(p.id));
  const cloudSelected = advanced ? selected.filter((p) => p.kind === 'cloud') : [];
  const audio = recorder.state.status === 'recorded' ? recorder.state.audio : null;
  let blocker: string | null = null;
  if (!audio) blocker = 'Nimm etwas auf oder wähle eine Audiodatei.';
  else if (!advanced && !localProvider) blocker = 'Auf dem PC ist noch kein lokales Spracherkennungsmodell verfügbar.';
  else if (selectedIds.some((id) => !id) || new Set(selectedIds).size !== selectedIds.length)
    blocker = 'Wähle verfügbare, unterschiedliche Anbieter.';
  else if (selected.some((p) => !p.available)) blocker = 'Ein ausgewählter Anbieter ist nicht verfügbar.';
  else if (cloudSelected.length > 0 && !consent) blocker = 'Bestätige zuerst die Cloud-Zustimmung.';

  const submit = useCallback(async (automatic = false, completedAudio?: RecordedAudio) => {
    const clip = completedAudio ?? audio;
    if (!clip || (!automatic && blocker) || submittingRef.current || deletingRef.current || discardedAudio.current.has(clip.blob)) return;
    if (automatic && attemptedAudio.current.has(clip.blob)) return;
    // Automatic uploads are limited to local recognition; cloud is always an explicit action.
    if (automatic && (advanced || clip.source !== 'microphone' || !localProvider)) return;
    const ids = advanced ? (mode === 'compare' ? [providerA, providerB] : [providerA]) : [localProvider?.id ?? ''];
    if (automatic && providers.some((p) => ids.includes(p.id) && p.kind === 'cloud')) return;
    const primaryProvider = ids[0];
    if (!primaryProvider) return;
    submittingRef.current = true;
    attemptedAudio.current.add(clip.blob);
    setSubmitting(true);
    setSubmitError(null);
    setDeleteError(null);
    const options = {
      audio: clip.blob, filename: clip.filename, source: clip.source,
      outputStyle: advanced ? outputStyle : 'standard_german' as OutputStyle,
      contextHint: advanced ? contextHint : '', retainAudio,
    };
    try {
      const response = advanced && mode === 'compare'
        ? await api.compare(ids, options)
        : await api.transcribe(primaryProvider, options);
      const next = { recording: response.recording, outcome: 'outcome' in response ? response.outcome : undefined, fresh: !advanced };
      if (discardedAudio.current.has(clip.blob)) {
        // The server may have already saved the audio. Finish the request, then
        // delete that exact recording, without presenting or sending it to Claude.
        try {
          await api.deleteRecording(response.recording.id);
        } catch (error) {
          if (!(error instanceof ApiError && error.status === 404)) {
            handleAuthError(error);
            setResult({ ...next, fresh: false });
            setDeleteError('Aufnahme konnte nicht gelöscht werden. Bitte nochmals löschen.');
          }
        }
      } else {
        setResult(next);
        processedRecording.current = { blob: clip.blob, id: response.recording.id };
        setProcessedBlob(clip.blob);
      }
      void refreshHistory();
    } catch (error) {
      if (!handleAuthError(error)) {
        if (discardedAudio.current.has(clip.blob)) {
          setDeleteError('Verbindung unterbrochen. Bitte prüfe den Verlauf, falls die Aufnahme gespeichert wurde.');
          void refreshHistory();
        } else setSubmitError(asApiError(error, 'Die Erkennung ist fehlgeschlagen.'));
      }
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
      setDiscarding(false);
    }
  }, [audio, blocker, advanced, localProvider, mode, providerA, providerB, providers,
    outputStyle, contextHint, retainAudio, refreshHistory, handleAuthError]);

  useEffect(() => {
    automaticSubmitRef.current = (clip) => { void submit(true, clip); };
  }, [submit]);

  const updateTranscription = useCallback((recordingId: string, transcription: Transcription) => {
    if (transcription.recording_id !== recordingId) return;
    setResult((current) => current?.recording.id === recordingId ? {
      ...current,
      recording: { ...current.recording, transcriptions: current.recording.transcriptions.map(
        (t) => t.id === transcription.id ? transcription : t,
      ) },
    } : current);
    void refreshHistory();
    if (transcription.review?.verified_against_audio) {
      void api.recording(recordingId).then((recording) => {
        setResult((current) => current?.recording.id === recordingId ? { ...current, recording } : current);
      }, handleAuthError);
    }
  }, [refreshHistory, handleAuthError]);

  async function removeRecording(id: string) {
    if (deletingRef.current) return;
    deletingRef.current = true;
    setDeletingId(id);
    setDeleteError(null);
    try {
      try {
        await api.deleteRecording(id);
      } catch (error) {
        if (!(error instanceof ApiError && error.status === 404)) throw error;
      }
      const linked = processedRecording.current;
      if (linked?.id === id) {
        if (audio?.blob === linked.blob) recorder.reset();
        processedRecording.current = null;
        setProcessedBlob(null);
      }
      setResult((current) => current?.recording.id === id ? null : current);
      await refreshHistory();
    } catch (error) {
      if (!handleAuthError(error)) setDeleteError('Aufnahme konnte nicht gelöscht werden. Bitte nochmals versuchen.');
    } finally {
      deletingRef.current = false;
      setDeletingId(null);
    }
  }

  function discardCurrentAudio() {
    if (!audio || deletingRef.current) return;
    setDeleteError(null);
    setSubmitError(null);
    if (submittingRef.current) {
      discardedAudio.current.add(audio.blob);
      recorder.reset();
      setDiscarding(true);
      return;
    }
    const linked = processedRecording.current;
    if (linked?.blob === audio.blob) {
      void removeRecording(linked.id);
    } else recorder.reset();
  }

  async function deleteRecording(item: RecordingItem) {
    await removeRecording(item.id);
  }

  const failedResults = submitError?.code === 'all_providers_failed'
    ? submitError.details.results as { provider_label: string; error: { message: string } }[] | undefined
    : undefined;
  const showSubmit = advanced || (audio && (audio.source === 'upload' || submitError) && audio.blob !== processedBlob);

  return (
    <div className="app">
      <header className="app__header">
        <div className="brand">
          <img src="/icons/icon.svg" alt="" width="32" height="32" />
          <div><h1>SwissVoice</h1><p className="muted small">Sprich, wie du sprichst.</p></div>
        </div>
        <span className="local-badge">Dein PC übernimmt</span>
      </header>
      <main className="app__main">
        {needsToken ? <TokenPrompt onSubmit={(token) => { setAccessToken(token); loadConfig(); }} />
          : loadError ? (
            <div className="card">
              <p className="alert alert--error" role="alert">{loadError.message}</p>
              <button type="button" className="button" onClick={loadConfig}>Nochmals verbinden</button>
            </div>
          ) : (
            <>
              <section className="card capture capture--simple">
                <h2>Einfach Schweizerdeutsch reden</h2>
                <p className="muted">Aufnehmen, stoppen, Text prüfen. Nach dem Stopp startet die lokale Erkennung.</p>
                <RecorderPanel recorder={recorder} maxSeconds={maxSeconds} disabled={submitting || !!deletingId || !config}
                  automatic={!advanced} onDiscard={discardCurrentAudio} discardDisabled={!!deletingId} />
                {!localProvider && config && !advanced && <p className="alert" role="status">
                  Noch kein lokales Modell verfügbar. Unter «Erweitert» siehst du den Status.
                </p>}
                {localProvider?.kind === 'fixture' && <p className="alert" role="note">
                  TESTMODUS: feste Beispieltexte, keine echte Spracherkennung.
                </p>}
                {submitting && <p className="processing-status" role="status">
                  <span className="spinner" aria-hidden="true" /> {discarding ? 'Aufnahme wird verworfen. App bitte geöffnet lassen.' : 'Dein PC transkribiert…'}
                </p>}
                <details className="preferences">
                  <summary>Einstellungen</summary>
                  <label className="preference">
                    <input type="checkbox" checked={retainAudio} disabled={submitting}
                      onChange={(e) => {
                        setRetainAudio(e.target.checked);
                        savePreference(RETENTION_KEY, e.target.checked);
                      }} />
                    <span>Aufnahmen auf meinem PC aufbewahren
                      <small>Zum späteren Anhören und Prüfen. Gilt für neue Aufnahmen; vorhandene bleiben unverändert.</small>
                    </span>
                  </label>
                  <label className="preference">
                    <input type="checkbox" checked={assistantConsent}
                      onChange={(e) => {
                        setAssistantConsent(e.target.checked);
                        savePreference(ASSISTANT_KEY, e.target.checked);
                      }} />
                    <span>Claude darf meinen Text für Korrekturvorschläge erhalten
                      <small>Über dein Claude-Abo. Nur Text wird gesendet, kein Audio. Gilt für neue Transkripte.</small>
                    </span>
                  </label>
                  <p className="muted small">
                    {assistant?.available ? 'Claude ist über dein Abo bereit.' :
                      assistant?.reason ?? 'Claude ist momentan nicht verfügbar. Du kannst deinen Text direkt prüfen.'}
                  </p>
                </details>
                <details className="advanced-settings" open={advanced}
                  onToggle={(event) => setAdvanced(event.currentTarget.open)}>
                  <summary>Erweitert: Anbieter, Vergleich und Ausgabe</summary>
                  <p className="muted small">Hier startest du die Erkennung selbst. Cloud-Anbieter benötigen eine separate Zustimmung.</p>
                  <ProviderControls providers={providers} mode={mode} onModeChange={setMode}
                    providerA={providerA} providerB={providerB} onProviderA={setProviderA}
                    onProviderB={setProviderB} outputStyle={outputStyle} onOutputStyle={setOutputStyle}
                    contextHint={contextHint} onContextHint={setContextHint} disabled={submitting} />
                </details>
                <CloudNotice cloudProviders={cloudSelected} consented={consent} onConsent={(value) => {
                  setConsent(value); savePreference(CONSENT_KEY, value);
                }} />
                {showSubmit && <div className="submit">
                  <button type="button" className="button button--primary button--large"
                    onClick={() => void submit()} disabled={!!blocker || submitting || !!deletingId} aria-describedby="submit-hint">
                    {submitting ? 'Erkennung läuft…' : advanced
                      ? (mode === 'compare' ? 'Compare' : 'Transcribe')
                      : submitError ? 'Nochmals versuchen' : 'Datei transkribieren'}
                  </button>
                  <p id="submit-hint" className="muted small">{blocker ?? ''}</p>
                </div>}
                {deleteError && !result && <p className="alert alert--error" role="alert">{deleteError}</p>}
                {submitError && <div className="alert alert--error" role="alert">
                  <p>{submitError.message}</p>
                  <p>Deine Aufnahme bleibt hier erhalten. Du kannst sie anhören und nochmals versuchen.</p>
                  {failedResults && <ul>{failedResults.map((r) =>
                    <li key={r.provider_label}>{r.provider_label}: {r.error.message}</li>,
                  )}</ul>}
                </div>}
              </section>

              {result && <>
                {deleteError && <p className="alert alert--error" role="alert">{deleteError}</p>}
                <QuickReview key={result.recording.id} recording={result.recording} assistant={assistant}
                  assistantConsent={assistantConsent} autoSuggest={!!result.fresh}
                  suggestionAttempts={suggestionAttempts}
                  onUpdate={updateTranscription} onAuthError={handleAuthError}
                  onDelete={() => void removeRecording(result.recording.id)} deleting={!!deletingId} />
                {!result.recording.transcriptions.some((t) => t.status === 'succeeded') &&
                  <button type="button" className="button button--ghost button--discard" disabled={!!deletingId}
                    onClick={() => void removeRecording(result.recording.id)}>Aufnahme löschen</button>}
                <details className="technical-results" open={advanced}>
                  <summary>Rohtext, Vergleich und geprüfte Referenz</summary>
                  <p className="muted small">«Passt» übernimmt deinen Text. Eine Referenz für Qualitätsmessungen entsteht erst nach dem bewussten Prüfen mit der Aufnahme.</p>
                  <ResultView key={result.recording.id} recording={result.recording} outcome={result.outcome}
                    onChange={(recording) => {
                      setResult((current) => current?.recording.id === recording.id ? { ...current, recording } : current);
                      void refreshHistory();
                    }} />
                </details>
              </>}
              <HistoryList items={history} total={historyTotal} loading={historyLoading}
                onOpen={(recording) => {
                  setResult({ recording, fresh: false });
                  window.scrollTo({ top: 0, behavior: 'smooth' });
                }} onDelete={deleteRecording} />
            </>
          )}
      </main>
      <footer className="app__footer muted small">
        Lokale Erkennung auf deinem PC. Verlauf und bestätigter Text werden dort gespeichert.
        {retainAudio ? ' Neue Aufnahmen werden aufbewahrt.' : ' Neue Audiodateien werden nach der Erkennung gelöscht.'}
      </footer>
    </div>
  );
}