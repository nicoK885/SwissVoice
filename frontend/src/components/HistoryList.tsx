import { useState } from 'react';
import type { RecordingItem } from '../api';
import { formatDateTime } from '../format';

interface Props {
  items: RecordingItem[];
  total: number;
  loading: boolean;
  onOpen: (recording: RecordingItem) => void;
  onDelete: (recording: RecordingItem) => Promise<void>;
}
function isPending(item: RecordingItem) {
  return item.transcriptions.some((t) => t.status === 'succeeded' && t.review?.state !== 'accepted');
}
function HistoryEntry({ item, onOpen, onDelete }: {
  item: RecordingItem; onOpen: Props['onOpen']; onDelete: Props['onDelete'];
}) {
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const first = item.transcriptions.find((t) => t.status === 'succeeded');
  const state = first?.review?.state ?? 'pending';
  const reference = item.reference_standard_german ?? item.reference_swiss_german;
  return (
    <li className="history-item" data-testid="history-item">
      <div className="history-item__head">
        <span className="history-item__date">{formatDateTime(item.created_at)}</span>
        <span className={'review-state review-state--' + state}>
          {state === 'accepted' ? 'Übernommen' : state === 'deferred' ? 'Für später' : 'Noch prüfen'}
        </span>
      </div>
      <p className="muted small">{item.duration_seconds.toFixed(1)} s · {item.source === 'upload' ? 'Datei' : 'Aufnahme'}
        {item.audio_retained ? ' · Audio aufbewahrt' : ''}</p>
      <ul className="history-item__transcripts">
        {item.transcriptions.map((t) => <li key={t.id}>
          <div className={t.status === 'failed' ? 'alert--error small' : 'history-item__text'}>
            {t.status === 'failed' ? 'Fehlgeschlagen: ' + (t.error?.message ?? '') :
              t.review?.state === 'accepted' ? t.review.accepted_text ?? t.text : t.text}
          </div>
          {item.transcriptions.length > 1 && <span className="muted small">{t.provider_label}</span>}
        </li>)}
      </ul>
      {reference && <div className="history-item__reference">
        <span className="muted small">Geprüfte Referenz:</span> {reference}
      </div>}
      <div className="history-item__actions">
        <button type="button" className="button button--ghost" onClick={() => onOpen(item)}>Öffnen</button>
        {confirming ? <>
          <button type="button" className="button button--danger" disabled={deleting} onClick={async () => {
            setDeleting(true);
            try { await onDelete(item); }
            finally { setDeleting(false); setConfirming(false); }
          }}>{deleting ? 'Wird gelöscht…' : 'Endgültig löschen'}</button>
          <button type="button" className="button button--ghost" onClick={() => setConfirming(false)}>Abbrechen</button>
        </> : <button type="button" className="button button--ghost" onClick={() => setConfirming(true)}
          aria-label={'Aufnahme vom ' + formatDateTime(item.created_at) + ' löschen'}>Löschen</button>}
      </div>
    </li>
  );
}
export function HistoryList({ items, total, loading, onOpen, onDelete }: Props) {
  const [pendingOnly, setPendingOnly] = useState(false);
  const pending = items.filter(isPending);
  const visible = pendingOnly ? pending : items;
  return (
    <section className="card history" aria-label="Verlauf">
      <header className="history__header">
        <h2>Dein Verlauf</h2>
        <span className="muted small">{loading ? 'Lädt…' : total + (total === 1 ? ' Aufnahme' : ' Aufnahmen')}</span>
      </header>
      <div className="history-filters">
        <button type="button" className="button button--ghost" aria-pressed={!pendingOnly}
          onClick={() => setPendingOnly(false)}>Alle</button>
        <button type="button" className="button button--ghost" aria-pressed={pendingOnly}
          onClick={() => setPendingOnly(true)}>Noch prüfen ({pending.length})</button>
      </div>
      {visible.length === 0 && !loading ? <p className="muted">
        {pendingOnly ? 'Alles erledigt. Hier erscheinen offene und aufgeschobene Texte.' :
          'Noch keine Transkripte. Dein Verlauf wird auf deinem PC gespeichert.'}
      </p> : <ul className="history__list">
        {visible.map((item) => <HistoryEntry key={item.id} item={item} onOpen={onOpen} onDelete={onDelete} />)}
      </ul>}
      {total > items.length && <p className="muted small">Angezeigt werden die letzten {items.length} Aufnahmen.</p>}
    </section>
  );
}
