// Pure recorder state machine. Every transition is guarded so that double clicks or
// late browser events cannot start a second recording or duplicate a result.

export type RecorderErrorCode =
  | 'unsupported'
  | 'insecure_context'
  | 'permission_denied'
  | 'no_microphone'
  | 'recording_failed'
  | 'empty_recording';

export interface RecordedAudio {
  blob: Blob;
  url: string;
  mimeType: string;
  durationMs: number;
  source: 'microphone' | 'upload';
  filename: string;
}

export type RecorderState =
  | { status: 'idle' }
  | { status: 'requesting' }
  | { status: 'recording'; startedAt: number; elapsedMs: number }
  | { status: 'stopping'; elapsedMs: number }
  | { status: 'recorded'; audio: RecordedAudio }
  | { status: 'error'; error: RecorderErrorCode };

export type RecorderAction =
  | { type: 'request' }
  | { type: 'started'; at: number }
  | { type: 'tick'; now: number }
  | { type: 'stop' }
  | { type: 'stopped'; audio: RecordedAudio }
  | { type: 'loaded'; audio: RecordedAudio }
  | { type: 'failed'; error: RecorderErrorCode }
  | { type: 'reset' }
  | { type: 'cancel' };

export const initialRecorderState: RecorderState = { status: 'idle' };

export function recorderReducer(state: RecorderState, action: RecorderAction): RecorderState {
  switch (action.type) {
    case 'request':
      return state.status === 'idle' || state.status === 'recorded' || state.status === 'error'
        ? { status: 'requesting' }
        : state;
    case 'started':
      return state.status === 'requesting'
        ? { status: 'recording', startedAt: action.at, elapsedMs: 0 }
        : state;
    case 'tick':
      return state.status === 'recording'
        ? { ...state, elapsedMs: Math.max(0, action.now - state.startedAt) }
        : state;
    case 'stop':
      return state.status === 'recording' ? { status: 'stopping', elapsedMs: state.elapsedMs } : state;
    case 'stopped':
      return state.status === 'recording' || state.status === 'stopping'
        ? { status: 'recorded', audio: action.audio }
        : state;
    case 'loaded':
      return state.status === 'recording' || state.status === 'requesting' || state.status === 'stopping'
        ? state
        : { status: 'recorded', audio: action.audio };
    case 'failed':
      return { status: 'error', error: action.error };
    case 'reset':
      return state.status === 'recording' || state.status === 'stopping' ? state : initialRecorderState;
    case 'cancel':
      return initialRecorderState;
  }
}

export const recorderErrorMessages: Record<RecorderErrorCode, string> = {
  unsupported: 'This browser cannot record audio. Try a current version of Safari, Chrome or Edge, or upload a file.',
  insecure_context:
    'Microphone access requires a secure (HTTPS) connection. Open SwissVoice via https:// or localhost.',
  permission_denied:
    'Microphone access was denied. Allow microphone access for this site in your browser settings, then try again.',
  no_microphone: 'No microphone was found. Connect a microphone and try again.',
  recording_failed: 'Recording failed. Please try again.',
  empty_recording: 'The recording was empty. Please try again and speak for at least a second.',
};
