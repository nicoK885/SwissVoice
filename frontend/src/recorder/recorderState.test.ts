import { describe, expect, it } from 'vitest';
import { initialRecorderState, recorderReducer, type RecordedAudio, type RecorderState } from './recorderState';

const audio: RecordedAudio = {
  blob: new Blob(['x']),
  url: 'blob:x',
  mimeType: 'audio/webm',
  durationMs: 1000,
  source: 'microphone',
  filename: 'recording.webm',
};

function run(...actions: Parameters<typeof recorderReducer>[1][]): RecorderState {
  return actions.reduce(recorderReducer, initialRecorderState);
}

describe('recorderReducer', () => {
  it('walks through a full recording', () => {
    expect(run({ type: 'request' })).toEqual({ status: 'requesting' });
    expect(run({ type: 'request' }, { type: 'started', at: 1000 })).toEqual({
      status: 'recording',
      startedAt: 1000,
      elapsedMs: 0,
    });
    const recording = run({ type: 'request' }, { type: 'started', at: 1000 }, { type: 'tick', now: 3500 });
    expect(recording).toMatchObject({ status: 'recording', elapsedMs: 2500 });
    expect(recorderReducer(recording, { type: 'stop' })).toEqual({ status: 'stopping', elapsedMs: 2500 });
    expect(run({ type: 'request' }, { type: 'started', at: 0 }, { type: 'stop' }, { type: 'stopped', audio })).toEqual({
      status: 'recorded',
      audio,
    });
  });

  it('ignores a second start while requesting or recording', () => {
    const requesting = run({ type: 'request' });
    expect(recorderReducer(requesting, { type: 'request' })).toBe(requesting);
    const recording = run({ type: 'request' }, { type: 'started', at: 0 });
    expect(recorderReducer(recording, { type: 'request' })).toBe(recording);
    expect(recorderReducer(recording, { type: 'started', at: 5 })).toBe(recording);
  });

  it('does not duplicate a result when stop events arrive twice', () => {
    const done = run({ type: 'request' }, { type: 'started', at: 0 }, { type: 'stopped', audio });
    const second = { ...audio, url: 'blob:y' };
    expect(recorderReducer(done, { type: 'stopped', audio: second })).toBe(done);
  });

  it('ignores ticks and stop outside of recording', () => {
    expect(recorderReducer(initialRecorderState, { type: 'tick', now: 10 })).toBe(initialRecorderState);
    expect(recorderReducer(initialRecorderState, { type: 'stop' })).toBe(initialRecorderState);
  });

  it('records permission errors and allows retrying', () => {
    const failed = run({ type: 'request' }, { type: 'failed', error: 'permission_denied' });
    expect(failed).toEqual({ status: 'error', error: 'permission_denied' });
    expect(recorderReducer(failed, { type: 'request' })).toEqual({ status: 'requesting' });
  });

  it('cannot reset or load a file while recording', () => {
    const recording = run({ type: 'request' }, { type: 'started', at: 0 });
    expect(recorderReducer(recording, { type: 'reset' })).toBe(recording);
    expect(recorderReducer(recording, { type: 'loaded', audio })).toBe(recording);
  });

  it('accepts an uploaded file and resets to idle', () => {
    const loaded = recorderReducer(initialRecorderState, { type: 'loaded', audio: { ...audio, source: 'upload' } });
    expect(loaded.status).toBe('recorded');
    expect(recorderReducer(loaded, { type: 'reset' })).toEqual(initialRecorderState);
  });
});
