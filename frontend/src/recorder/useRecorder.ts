import { useCallback, useEffect, useReducer, useRef } from 'react';
import { extensionFor, isRecordingSupported, pickMimeType } from './mime';
import {
  initialRecorderState,
  recorderReducer,
  type RecordedAudio,
  type RecorderErrorCode,
  type RecorderState,
} from './recorderState';

export interface Recorder {
  state: RecorderState;
  start: () => Promise<void>;
  stop: () => void;
  cancel: () => void;
  reset: () => void;
  loadFile: (file: File) => void;
}

function mapGetUserMediaError(error: unknown): RecorderErrorCode {
  const name = error instanceof DOMException || error instanceof Error ? error.name : '';
  if (name === 'NotAllowedError' || name === 'SecurityError' || name === 'PermissionDeniedError') {
    return 'permission_denied';
  }
  if (name === 'NotFoundError' || name === 'OverconstrainedError' || name === 'DevicesNotFoundError') {
    return 'no_microphone';
  }
  return 'recording_failed';
}

/**
 * Microphone recording with MediaRecorder. The microphone is only requested when
 * `start()` is called by a user action, and it is released as soon as recording stops.
 */
export function useRecorder(maxSeconds: number, onRecorded?: (audio: RecordedAudio) => void): Recorder {
  const [state, dispatch] = useReducer(recorderReducer, initialRecorderState);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const timerRef = useRef<number | null>(null);
  const urlRef = useRef<string | null>(null);
  const busyRef = useRef(false);
  const onRecordedRef = useRef(onRecorded);
  useEffect(() => { onRecordedRef.current = onRecorded; }, [onRecorded]);

  const releaseStream = useCallback(() => {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const revokeUrl = useCallback(() => {
    if (urlRef.current) URL.revokeObjectURL(urlRef.current);
    urlRef.current = null;
  }, []);

  const stop = useCallback(() => {
    const recorder = recorderRef.current;
    if (recorder && recorder.state === 'recording') {
      dispatch({ type: 'stop' });
      recorder.stop();
    }
  }, []);

  const cancel = useCallback(() => {
    const recorder = recorderRef.current;
    if (!recorder) return;
    // Detach callbacks before stopping so cancellation never submits audio,
    // including a late MediaRecorder stop event in Safari.
    recorderRef.current = null;
    recorder.onstop = null;
    recorder.ondataavailable = null;
    recorder.onerror = null;
    if (recorder.state !== 'inactive') recorder.stop();
    releaseStream();
    revokeUrl();
    busyRef.current = false;
    dispatch({ type: 'cancel' });
  }, [releaseStream, revokeUrl]);

  const start = useCallback(async () => {
    // Guard against double taps while permission is pending or a recording runs.
    if (busyRef.current || recorderRef.current?.state === 'recording') return;
    if (typeof window !== 'undefined' && window.isSecureContext === false) {
      dispatch({ type: 'failed', error: 'insecure_context' });
      return;
    }
    if (!isRecordingSupported()) {
      dispatch({ type: 'failed', error: 'unsupported' });
      return;
    }
    busyRef.current = true;
    revokeUrl();
    dispatch({ type: 'request' });

    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
      });
    } catch (error) {
      busyRef.current = false;
      dispatch({ type: 'failed', error: mapGetUserMediaError(error) });
      return;
    }
    streamRef.current = stream;

    const mimeType = pickMimeType();
    let recorder: MediaRecorder;
    try {
      recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
    } catch {
      releaseStream();
      busyRef.current = false;
      dispatch({ type: 'failed', error: 'unsupported' });
      return;
    }
    recorderRef.current = recorder;

    const chunks: Blob[] = [];
    const startedAt = Date.now();
    recorder.ondataavailable = (event: BlobEvent) => {
      if (event.data && event.data.size > 0) chunks.push(event.data);
    };
    recorder.onerror = () => {
      if (recorderRef.current !== recorder) return;
      releaseStream();
      recorderRef.current = null;
      busyRef.current = false;
      dispatch({ type: 'failed', error: 'recording_failed' });
    };
    recorder.onstop = () => {
      if (recorderRef.current !== recorder) return;
      releaseStream();
      recorderRef.current = null;
      busyRef.current = false;
      // Safari may report an empty recorder.mimeType; keep the type we asked for.
      const type = recorder.mimeType || mimeType || chunks[0]?.type || 'audio/webm';
      const blob = new Blob(chunks, { type });
      if (blob.size === 0) {
        dispatch({ type: 'failed', error: 'empty_recording' });
        return;
      }
      const url = URL.createObjectURL(blob);
      urlRef.current = url;
      const audio: RecordedAudio = {
        blob,
        url,
        mimeType: type,
        durationMs: Date.now() - startedAt,
        source: 'microphone',
        filename: `recording.${extensionFor(type)}`,
      };
      dispatch({ type: 'stopped', audio });
      onRecordedRef.current?.(audio);
    };

    recorder.start();
    dispatch({ type: 'started', at: startedAt });
    timerRef.current = window.setInterval(() => {
      const now = Date.now();
      dispatch({ type: 'tick', now });
      if (now - startedAt >= maxSeconds * 1000) stop();
    }, 200);
  }, [maxSeconds, releaseStream, revokeUrl, stop]);

  const reset = useCallback(() => {
    if (recorderRef.current?.state === 'recording') return;
    revokeUrl();
    dispatch({ type: 'reset' });
  }, [revokeUrl]);

  const loadFile = useCallback(
    (file: File) => {
      if (recorderRef.current?.state === 'recording' || busyRef.current) return;
      revokeUrl();
      const url = URL.createObjectURL(file);
      urlRef.current = url;
      const type = file.type || 'application/octet-stream';
      dispatch({
        type: 'loaded',
        audio: { blob: file, url, mimeType: type, durationMs: 0, source: 'upload', filename: file.name || `upload.${extensionFor(type)}` },
      });
    },
    [revokeUrl],
  );

  useEffect(
    () => () => {
      if (recorderRef.current?.state === 'recording') {
        recorderRef.current.onstop = null;
        recorderRef.current.stop();
      }
      releaseStream();
      revokeUrl();
    },
    [releaseStream, revokeUrl],
  );

  return { state, start, stop, cancel, reset, loadFile };
}