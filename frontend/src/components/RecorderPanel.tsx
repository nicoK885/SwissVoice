import { useRef } from 'react';
import type { Recorder } from '../recorder/useRecorder';
import { recorderErrorMessages } from '../recorder/recorderState';
import { formatClock } from '../format';

function MicIcon() {
  return (
    <svg viewBox="0 0 24 24" width="40" height="40" aria-hidden="true">
      <path
        fill="currentColor"
        d="M12 14a3 3 0 0 0 3-3V5a3 3 0 1 0-6 0v6a3 3 0 0 0 3 3Zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2Z"
      />
    </svg>
  );
}

function StopIcon() {
  return (
    <svg viewBox="0 0 24 24" width="34" height="34" aria-hidden="true">
      <rect x="6" y="6" width="12" height="12" rx="2.5" fill="currentColor" />
    </svg>
  );
}

interface Props {
  recorder: Recorder;
  maxSeconds: number;
  disabled: boolean;
}

export function RecorderPanel({ recorder, maxSeconds, disabled }: Props) {
  const { state } = recorder;
  const fileInput = useRef<HTMLInputElement>(null);
  const recording = state.status === 'recording' || state.status === 'stopping';
  const elapsed = state.status === 'recording' || state.status === 'stopping' ? state.elapsedMs : 0;

  let hint = 'Tap to start recording';
  if (state.status === 'requesting') hint = 'Waiting for microphone permission…';
  else if (state.status === 'recording') hint = 'Recording… tap to stop';
  else if (state.status === 'stopping') hint = 'Finishing recording…';
  else if (state.status === 'recorded') hint = 'Recording ready. Listen, then transcribe.';

  return (
    <section className="recorder" aria-label="Recorder">
      <button
        type="button"
        className={`mic-button${recording ? ' mic-button--recording' : ''}`}
        aria-pressed={recording}
        aria-label={recording ? 'Stop recording' : 'Start recording'}
        disabled={disabled || state.status === 'requesting' || state.status === 'stopping'}
        onClick={() => (recording ? recorder.stop() : void recorder.start())}
      >
        {recording ? <StopIcon /> : <MicIcon />}
      </button>

      <div className="recorder__timer" aria-live="off">
        <span data-testid="timer">{formatClock(elapsed)}</span>
        <span className="muted"> / {formatClock(maxSeconds * 1000)}</span>
      </div>
      <p className="recorder__hint" role="status" aria-live="polite">
        {hint}
      </p>

      {state.status === 'error' && (
        <p className="alert alert--error" role="alert">
          {recorderErrorMessages[state.error]}
        </p>
      )}

      {state.status === 'recorded' && (
        <div className="preview">
          <audio controls src={state.audio.url} data-testid="preview" preload="metadata" />
          <div className="preview__meta muted">
            {state.audio.source === 'upload' ? `File: ${state.audio.filename}` : 'Microphone recording'}
            {' · '}
            {(state.audio.blob.size / 1024).toFixed(0)} kB
          </div>
          <button type="button" className="button button--ghost button--small" onClick={recorder.reset} disabled={disabled}>
            Discard
          </button>
        </div>
      )}

      {!recording && state.status !== 'requesting' && (
        <div className="recorder__upload">
          <button
            type="button"
            className="link-button"
            onClick={() => fileInput.current?.click()}
            disabled={disabled}
          >
            or upload an audio file
          </button>
          <input
            ref={fileInput}
            type="file"
            accept="audio/*,.webm,.m4a,.mp4,.ogg,.wav,.mp3,.flac"
            hidden
            data-testid="file-input"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) recorder.loadFile(file);
              event.target.value = '';
            }}
          />
        </div>
      )}
    </section>
  );
}
