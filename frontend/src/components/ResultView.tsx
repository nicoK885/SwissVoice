import { useState } from 'react';
import { api, ApiError, type ObservedStyle, type OutputStyle, type RecordingItem, type Transcription } from '../api';
import { CopyButton } from './CopyButton';
import { formatPercent, formatSeconds, OBSERVED_LABELS, STYLE_LABELS } from '../format';

interface Props {
  recording: RecordingItem;
  outcome?: 'complete' | 'partial';
  onChange: (recording: RecordingItem) => void;
}

function EvaluationLine({ t }: { t: Transcription }) {
  if (!t.evaluation) return null;
  const e = t.evaluation;
  return (
    <div className="evaluation" data-testid="evaluation">
      <span>
        WER <strong>{formatPercent(e.wer)}</strong>
      </span>
      <span>
        CER <strong>{formatPercent(e.cer)}</strong>
      </span>
      <span className="muted">
        {e.word_errors} word error{e.word_errors === 1 ? '' : 's'} / {e.reference_words} reference words
      </span>
      <span className="muted evaluation__basis">
        vs. {STYLE_LABELS[e.reference_style]} reference
        {e.style_basis === 'requested' ? ' (output style not yet checked)' : ''}
      </span>
    </div>
  );
}

function ResultCard({
  t,
  onObservedStyle,
  busy,
}: {
  t: Transcription;
  onObservedStyle: (t: Transcription, style: ObservedStyle) => void;
  busy: boolean;
}) {
  return (
    <article className={`result-card${t.status === 'failed' ? ' result-card--failed' : ''}`} data-testid="result-card">
      <header className="result-card__header">
        <div>
          <h3>{t.provider_label}</h3>
          <div className="muted small">{t.model}</div>
        </div>
        <span className={`badge ${t.status === 'succeeded' ? 'badge--ok' : 'badge--error'}`}>
          {t.status === 'succeeded' ? 'OK' : 'Failed'}
        </span>
      </header>

      {t.status === 'succeeded' ? (
        <p className="result-card__text" data-testid="result-text">
          {t.text || <span className="muted">(empty transcript)</span>}
        </p>
      ) : (
        <p className="alert alert--error" role="alert">
          {t.error?.message ?? 'Transcription failed.'} <span className="muted">({t.error?.code})</span>
        </p>
      )}

      <dl className="metrics">
        <div>
          <dt>Processing</dt>
          <dd>{formatSeconds(t.processing_ms)}</dd>
        </div>
        <div>
          <dt>Real-time factor</dt>
          <dd>{t.real_time_factor?.toFixed(2) ?? '–'}</dd>
        </div>
        <div>
          <dt>Requested</dt>
          <dd>{STYLE_LABELS[t.requested_style]}</dd>
        </div>
      </dl>

      {t.status === 'succeeded' && (
        <div className="result-card__actions">
          <CopyButton text={t.text ?? ''} />
          <label className="inline-field">
            <span className="muted small">Actual output:</span>
            <select
              value={t.observed_style}
              disabled={busy}
              onChange={(e) => onObservedStyle(t, e.target.value as ObservedStyle)}
              aria-label={`Actual output style of ${t.provider_label}`}
            >
              {(Object.keys(OBSERVED_LABELS) as ObservedStyle[]).map((style) => (
                <option key={style} value={style}>
                  {OBSERVED_LABELS[style]}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
      <EvaluationLine t={t} />
    </article>
  );
}

function referenceFor(recording: RecordingItem, style: OutputStyle): string | null {
  return style === 'standard_german' ? recording.reference_standard_german : recording.reference_swiss_german;
}

export function ResultView({ recording, outcome, onChange }: Props) {
  const succeeded = recording.transcriptions.filter((t) => t.status === 'succeeded');
  const anchor = succeeded[0] ?? recording.transcriptions[0];
  const [style, setStyle] = useState<OutputStyle>(anchor?.requested_style ?? 'standard_german');
  const [draft, setDraft] = useState<string>(referenceFor(recording, style) ?? succeeded[0]?.text ?? '');
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null);

  async function refresh() {
    onChange(await api.recording(recording.id));
  }

  async function saveReference() {
    if (!anchor || !recording.audio_retained || saving) return;
    setSaving(true);
    setMessage(null);
    try {
      await api.updateTranscription(anchor.id, { reference_text: draft, reference_style: style });
      await refresh();
      setMessage({ kind: 'ok', text: draft.trim() ? 'Correction saved as reference.' : 'Reference cleared.' });
    } catch (error) {
      setMessage({ kind: 'error', text: error instanceof ApiError ? error.message : 'Saving failed.' });
    } finally {
      setSaving(false);
    }
  }

  async function setObservedStyle(t: Transcription, observed: ObservedStyle) {
    setSaving(true);
    setMessage(null);
    try {
      await api.updateTranscription(t.id, { observed_style: observed });
      await refresh();
    } catch (error) {
      setMessage({ kind: 'error', text: error instanceof ApiError ? error.message : 'Saving failed.' });
    } finally {
      setSaving(false);
    }
  }

  function changeStyle(next: OutputStyle) {
    setStyle(next);
    const existing = referenceFor(recording, next);
    if (existing) setDraft(existing);
  }

  return (
    <section className="card results" aria-label="Transcription result" data-testid="results">
      <header className="results__header">
        <h2>{recording.transcriptions.length > 1 ? 'Comparison' : 'Transcription'}</h2>
        <div className="muted small">
          {recording.duration_seconds.toFixed(1)} s audio
          {outcome === 'partial' && <span className="badge badge--warn">Partial: one provider failed</span>}
        </div>
      </header>

      <div className={`results__grid${recording.transcriptions.length > 1 ? ' results__grid--multi' : ''}`}>
        {recording.transcriptions.map((t) => (
          <ResultCard key={t.id} t={t} onObservedStyle={setObservedStyle} busy={saving} />
        ))}
      </div>

      {anchor && succeeded.length > 0 && (
        <div className="correction">
          <h3>Mit der Aufnahme geprüfte Referenz</h3>
          <p className="muted small">
            Höre die Aufnahme an und gleiche den Text ab. Erst danach als geprüfte Referenz speichern.
            Der Rohtext bleibt unverändert; diese Referenz dient zur Berechnung der Fehlerraten.
          </p>
          <div className="field">
            <label className="field__label" htmlFor="reference-style">
              The corrected text is written in
            </label>
            <select id="reference-style" value={style} onChange={(e) => changeStyle(e.target.value as OutputStyle)}>
              {(Object.keys(STYLE_LABELS) as OutputStyle[]).map((s) => (
                <option key={s} value={s}>
                  {STYLE_LABELS[s]}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label className="sr-only" htmlFor="reference-text">
              Corrected text
            </label>
            <textarea
              id="reference-text"
              rows={4}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              data-testid="reference-input"
            />
          </div>
          {!recording.audio_retained && <p className="muted small">Die Aufnahme wurde nicht aufbewahrt. Eine Prüfung mit Audio ist deshalb hier nicht möglich.</p>}
          <div className="correction__actions">
            <button type="button" className="button button--primary" onClick={saveReference} disabled={saving || !recording.audio_retained}>
              {saving ? 'Saving…' : 'Save correction'}
            </button>
            <CopyButton text={draft} label="Copy corrected text" />
          </div>
          {message && (
            <p className={`alert ${message.kind === 'ok' ? 'alert--ok' : 'alert--error'}`} role="status">
              {message.text}
            </p>
          )}
        </div>
      )}
    </section>
  );
}