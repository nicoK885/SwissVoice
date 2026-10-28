import type { Provider } from '../api';

interface Props {
  cloudProviders: Provider[];
  consented: boolean;
  onConsent: (value: boolean) => void;
}

/** Explicit disclosure before any recording is sent to a third-party service. */
export function CloudNotice({ cloudProviders, consented, onConsent }: Props) {
  if (cloudProviders.length === 0) return null;
  const processors = [...new Set(cloudProviders.map((p) => p.data_processor ?? p.label))].join(', ');
  return (
    <div className="notice" role="note" aria-label="Cloud transcription notice">
      <p>
        <strong>Cloud transcription.</strong> When you press transcribe, this recording is uploaded
        to your SwissVoice server and sent to <strong>{processors}</strong> for processing. Nothing
        is uploaded before you press the button.
      </p>
      <label className="checkbox">
        <input type="checkbox" checked={consented} onChange={(e) => onConsent(e.target.checked)} />
        <span>I agree to send my recordings to {processors}.</span>
      </label>
    </div>
  );
}
