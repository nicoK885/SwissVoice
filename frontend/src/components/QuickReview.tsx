import { useCallback, useEffect, useRef, useState } from 'react';
import { api, type AssistantStatus, type OutputStyle, type RecordingItem, type Transcription } from '../api';

interface Props {
  recording: RecordingItem;
  assistant: AssistantStatus | null;
  assistantConsent: boolean;
  autoSuggest: boolean;
  suggestionAttempts: Set<string>;
  onUpdate: (recordingId: string, transcription: Transcription) => void;
  onAuthError: (error: unknown) => boolean;
  onDelete: () => void;
  deleting: boolean;
}

// Show the exact changed region; this is a text difference, not a confidence score.
export function SuggestionDiff({ original, suggested }: { original: string; suggested: string }) {
  const before = original.match(/\s+|\S+/g) ?? [];
  const after = suggested.match(/\s+|\S+/g) ?? [];
  let start = 0;
  while (start < before.length && start < after.length && before[start] === after[start]) start++;
  let end = 0;
  while (end < before.length - start && end < after.length - start
    && before[before.length - 1 - end] === after[after.length - 1 - end]) end++;
  const removed = before.slice(start, before.length - end).join('');
  const added = after.slice(start, after.length - end).join('');
  return <p className="suggestion-diff" data-testid="suggestion-diff">
    {after.slice(0, start).join('')}
    {removed && <del>{removed}</del>}
    {removed && added && ' '}
    {added && <mark>{added}</mark>}
    {end > 0 && after.slice(after.length - end).join('')}
  </p>;
}

function ReviewCard({ recording, transcription, assistant, assistantConsent, autoSuggest,
  suggestionAttempts, onUpdate, onAuthError, onDelete, deleting }: Props & { transcription: Transcription }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [verified, setVerified] = useState(false);
  const [referenceStyle, setReferenceStyle] = useState<OutputStyle>('standard_german');
  const [busy, setBusy] = useState<'save' | 'suggestion' | null>(null);
  const busyRef = useRef(false);
  const [error, setError] = useState<string | null>(null);
  const [suggestionError, setSuggestionError] = useState<string | null>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [audioLoading, setAudioLoading] = useState(false);
  const [copied, setCopied] = useState(false);
  const alive = useRef(true);
  const retainedUrl = useRef<string | null>(null);
  const review = transcription.review;
  const raw = transcription.text ?? '';
  const suggestion = review?.suggestion_status === 'ready' ? review.suggested_text : null;
  const candidate = review?.state === 'accepted' ? review.accepted_text ?? raw : suggestion ?? raw;
  const canSuggest = !deleting && assistantConsent && !!assistant?.available && transcription.requested_style === 'standard_german';

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      if (retainedUrl.current) URL.revokeObjectURL(retainedUrl.current);
    };
  }, []);

  const requestSuggestion = useCallback(async () => {
    if (deleting || !assistantConsent || !assistant?.available || transcription.requested_style !== 'standard_german' || busyRef.current) return;
    busyRef.current = true;
    suggestionAttempts.add(transcription.id);
    setBusy('suggestion');
    setSuggestionError(null);
    try {
      const updated = await api.suggest(transcription.id);
      if (alive.current) onUpdate(recording.id, updated);
    } catch (cause) {
      if (alive.current && !onAuthError(cause)) {
        setSuggestionError('Der Vorschlag ist momentan nicht verfügbar. Du kannst den erkannten Text direkt übernehmen oder ändern.');
      }
    } finally {
      busyRef.current = false;
      if (alive.current) setBusy(null);
    }
  }, [deleting, assistantConsent, assistant?.available, suggestionAttempts, transcription.id, transcription.requested_style, recording.id, onUpdate, onAuthError]);

  useEffect(() => {
    if (autoSuggest && canSuggest && !suggestionAttempts.has(transcription.id)
      && (!review || review.suggestion_status === 'not_requested')
      && review?.state !== 'accepted') void requestSuggestion();
  }, [autoSuggest, canSuggest, suggestionAttempts, transcription.id, review, requestSuggestion]);

  async function save(action: 'accept' | 'defer' | 'reset', text = candidate) {
    if (deleting || busyRef.current || (action === 'accept' && !text.trim())) return;
    busyRef.current = true;
    setBusy('save');
    setError(null);
    try {
      const updated = await api.updateReview(transcription.id, {
        action,
        ...(action === 'accept' ? {
          text: text.trim(),
          verified_against_audio: verified && recording.audio_retained,
          ...(verified && recording.audio_retained ? { reference_style: referenceStyle } : {}),
        } : {}),
      });
      if (alive.current) {
        onUpdate(recording.id, updated);
        setEditing(false);
        setVerified(false);
      }
    } catch (cause) {
      if (alive.current && !onAuthError(cause)) setError('Speichern fehlgeschlagen. Dein Text bleibt hier. Bitte nochmals versuchen.');
    } finally {
      busyRef.current = false;
      if (alive.current) setBusy(null);
    }
  }

  async function loadAudio() {
    if (audioLoading || audioUrl) return;
    setAudioLoading(true);
    setError(null);
    try {
      // Fetch with Authorization; never expose a token in an audio URL.
      const blob = await api.recordingAudio(recording.id);
      if (!alive.current) return;
      const url = URL.createObjectURL(blob);
      retainedUrl.current = url;
      setAudioUrl(url);
    } catch (cause) {
      if (alive.current && !onAuthError(cause)) setError('Die gespeicherte Aufnahme konnte nicht geladen werden.');
    } finally {
      if (alive.current) setAudioLoading(false);
    }
  }

  const suggestionFailed = review?.suggestion_status === 'failed' || suggestionError !== null;
  return (
    <section className="card quick-review" aria-label="Text prüfen" data-testid="quick-review">
      <header className="review-heading">
        <h2>{review?.state === 'accepted' ? 'Dein Text' : 'Passt das so?'}</h2>
        <span className={'review-state review-state--' + (review?.state ?? 'pending')}>
          {review?.state === 'accepted' ? 'Übernommen' : review?.state === 'deferred' ? 'Für später' : 'Noch prüfen'}
        </span>
      </header>
      {busy === 'suggestion' && <p className="processing-status" role="status">
        <span className="spinner" aria-hidden="true" /> Claude schlägt eine Korrektur vor…
      </p>}
      {suggestionFailed && <p className="alert" role="status">
        {suggestionError ?? 'Claude konnte keinen Vorschlag erstellen. Dein erkannter Text ist vollständig erhalten.'}
      </p>}
      {suggestion && review?.state !== 'accepted' && !editing && <>
        <p className="suggestion-label">Vorschlag von Claude · bitte kurz prüfen</p>
        <SuggestionDiff original={raw} suggested={suggestion} />
        <p className="muted small">Durchgestrichen: entfernt. Markiert: vorgeschlagen. Claude kann den Sinn verändern.</p>
      </>}
      {editing ? (
        <div className="field">
          <label className="field__label" htmlFor={'review-' + transcription.id}>Deinen Text ändern</label>
          <textarea id={'review-' + transcription.id} rows={5} value={draft}
            onChange={(event) => setDraft(event.target.value)} disabled={deleting || busy !== null} />
        </div>
      ) : <p className="review-text" data-testid="review-text">{candidate}</p>}

      {error && <p className="alert alert--error" role="alert">{error}</p>}
      <div className="review-actions">
        {editing ? <>
          <button type="button" className="button button--primary" disabled={deleting || busy !== null || !draft.trim()}
            onClick={() => void save('accept', draft)}>Änderung übernehmen</button>
          <button type="button" className="button" disabled={deleting || busy !== null} onClick={() => setEditing(false)}>Abbrechen</button>
        </> : <>
          <button type="button" className="button button--primary" disabled={deleting || busy !== null}
            onClick={() => void save('accept')}>Passt</button>
          <button type="button" className="button" disabled={deleting || busy !== null}
            onClick={() => { setDraft(candidate); setEditing(true); }}>Ändern</button>
          <button type="button" className="button button--ghost" disabled={deleting || busy !== null}
            onClick={() => void save('defer')}>Später</button>
        </>}
      </div>
      <div className="review-secondary">
        <button type="button" className="button button--ghost button--discard" disabled={deleting || busy === 'save'}
          onClick={onDelete}>{deleting ? 'Wird gelöscht…' : 'Aufnahme löschen'}</button>
        <button type="button" className="button button--ghost" onClick={async () => {
          try { await navigator.clipboard.writeText(candidate); if (alive.current) setCopied(true); }
          catch { if (alive.current) setError('Kopieren nicht möglich. Markiere den Text und kopiere ihn.'); }
        }}>{copied ? 'Kopiert ✓' : 'Text kopieren'}</button>
        {recording.audio_retained && !audioUrl && <button type="button" className="button button--ghost"
          disabled={deleting || audioLoading} onClick={() => void loadAudio()}>
          {audioLoading ? 'Lädt…' : 'Aufnahme anhören'}
        </button>}
        {canSuggest && !suggestion && !editing && <button type="button" className="button button--ghost"
          disabled={deleting || busy !== null} onClick={() => void requestSuggestion()}>
          {suggestionFailed ? 'Vorschlag nochmals versuchen' : 'Korrektur vorschlagen'}
        </button>}
      </div>
      {audioUrl && <audio className="saved-audio" controls src={audioUrl} preload="metadata" data-testid="saved-audio" />}
      {!recording.audio_retained && <p className="muted small">
        Audio wurde nicht aufbewahrt. Zum späteren Anhören kannst du vor der nächsten Aufnahme die Aufbewahrung einschalten.
      </p>}
      {assistantConsent && transcription.requested_style !== 'standard_german' && <p className="muted small">Die Korrekturhilfe ist für Hochdeutsch-Ausgaben verfügbar.</p>}
      <details className="review-original">
        <summary>Original und Qualitätsprüfung</summary>
        <p className="muted small">Unveränderter Text der Spracherkennung:</p>
        <p className="raw-text">{raw}</p>
        {suggestion && <button type="button" className="button button--ghost" disabled={deleting || busy !== null}
          onClick={() => { setDraft(raw); setEditing(true); }}>Original bearbeiten</button>}
        <label className="preference">
          <input type="checkbox" checked={verified} disabled={deleting || !recording.audio_retained || busy !== null}
            onChange={(e) => setVerified(e.target.checked)} />
          <span>Mit Aufnahme geprüft
            <small>Nur ankreuzen, wenn du den Text mit der Aufnahme abgeglichen hast.
              Mit «Passt» oder «Änderung übernehmen» wird dann eine geprüfte Referenz gespeichert.</small>
          </span>
        </label>
        {verified && <div className="field">
          <label className="field__label" htmlFor={'reference-review-' + transcription.id}>Sprache der geprüften Referenz</label>
          <select id={'reference-review-' + transcription.id} value={referenceStyle} disabled={deleting || busy !== null}
            onChange={(event) => setReferenceStyle(event.target.value as OutputStyle)}>
            <option value="standard_german">Hochdeutsch</option>
            <option value="swiss_german">Schweizerdeutsch</option>
          </select>
        </div>}
        {!recording.audio_retained && <p className="muted small">Dafür muss die Aufnahme auf dem PC aufbewahrt sein.</p>}
        {review?.verified_against_audio && <p className="muted small">Dieser Text wurde als mit der Aufnahme geprüft gespeichert.</p>}
        {review?.state === 'accepted' && <button type="button" className="button button--ghost"
          disabled={deleting || busy !== null} onClick={() => void save('reset')}>Erneut prüfen</button>}
      </details>
    </section>
  );
}

export function QuickReview(props: Props) {
  const transcription = props.recording.transcriptions.find((item) => item.status === 'succeeded');
  return transcription ? <ReviewCard key={transcription.id} {...props} transcription={transcription} /> : null;
}