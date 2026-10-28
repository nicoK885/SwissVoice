import { useState } from 'react';
import type { RecordingItem } from '../api';
import { formatDateTime, formatSeconds } from '../format';

interface Props {
  items: RecordingItem[];
  total: number;
  loading: boolean;
  onOpen: (recording: RecordingItem) => void;
  onDelete: (recording: RecordingItem) => Promise<void>;
}

function HistoryEntry({
  item,
  onOpen,
  onDelete,
}: {
  item: RecordingItem;
  onOpen: Props['onOpen'];
  onDelete: Props['onDelete'];
}) {
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const reference = item.reference_standard_german ?? item.reference_swiss_german;

  return (
    <li className="history-item" data-testid="history-item">
      <div className="history-item__head">
        <span className="history-item__date">{formatDateTime(item.created_at)}</span>
        <span className="muted small">
          {item.duration_seconds.toFixed(1)} s · {item.source === 'upload' ? 'upload' : 'mic'} ·{' '}
          <code title="Recording ID">{item.id.slice(0, 8)}</code>
        </span>
      </div>
      <ul className="history-item__transcripts">
        {item.transcriptions.map((t) => (
          <li key={t.id}>
            <span className="history-item__provider">{t.provider_label}</span>
            <span className="muted small"> · {formatSeconds(t.processing_ms)}</span>
            <div className={t.status === 'failed' ? 'alert--error small' : 'history-item__text'}>
              {t.status === 'failed' ? `Failed: ${t.error?.message ?? ''}` : t.text}
            </div>
          </li>
        ))}
      </ul>
      {reference && (
        <div className="history-item__reference">
          <span className="muted small">Corrected reference:</span> {reference}
        </div>
      )}
      <div className="history-item__actions">
        <button type="button" className="button button--ghost button--small" onClick={() => onOpen(item)}>
          Open
        </button>
        {confirming ? (
          <>
            <button
              type="button"
              className="button button--danger button--small"
              disabled={deleting}
              onClick={async () => {
                setDeleting(true);
                try {
                  await onDelete(item);
                } finally {
                  setDeleting(false);
                  setConfirming(false);
                }
              }}
            >
              {deleting ? 'Deleting…' : 'Delete permanently'}
            </button>
            <button type="button" className="button button--ghost button--small" onClick={() => setConfirming(false)}>
              Cancel
            </button>
          </>
        ) : (
          <button
            type="button"
            className="button button--ghost button--small"
            onClick={() => setConfirming(true)}
            aria-label={`Delete recording from ${formatDateTime(item.created_at)}`}
          >
            Delete
          </button>
        )}
      </div>
    </li>
  );
}

export function HistoryList({ items, total, loading, onOpen, onDelete }: Props) {
  return (
    <section className="card history" aria-label="History">
      <header className="history__header">
        <h2>History</h2>
        <span className="muted small">{loading ? 'Loading…' : `${total} recording${total === 1 ? '' : 's'}`}</span>
      </header>
      {items.length === 0 && !loading ? (
        <p className="muted">No transcriptions yet. Your history is stored only on your SwissVoice server.</p>
      ) : (
        <ul className="history__list">
          {items.map((item) => (
            <HistoryEntry key={item.id} item={item} onOpen={onOpen} onDelete={onDelete} />
          ))}
        </ul>
      )}
    </section>
  );
}
