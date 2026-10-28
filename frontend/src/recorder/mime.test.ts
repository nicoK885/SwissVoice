import { describe, expect, it } from 'vitest';
import { extensionFor, pickMimeType } from './mime';

describe('pickMimeType', () => {
  it('prefers WebM/Opus where available (Chrome, Edge, Firefox)', () => {
    expect(pickMimeType((t) => t.startsWith('audio/webm') || t === 'audio/mp4')).toBe('audio/webm;codecs=opus');
  });

  it('falls back to MP4 (iPhone Safari)', () => {
    expect(pickMimeType((t) => t === 'audio/mp4')).toBe('audio/mp4');
  });

  it('returns undefined when nothing is supported or detection is missing', () => {
    expect(pickMimeType(() => false)).toBeUndefined();
    expect(pickMimeType(undefined)).toBeUndefined();
  });

  it('survives a throwing isTypeSupported', () => {
    expect(
      pickMimeType((t) => {
        if (t.includes('webm')) throw new Error('boom');
        return t === 'audio/mp4';
      }),
    ).toBe('audio/mp4');
  });
});

describe('extensionFor', () => {
  it.each([
    ['audio/webm;codecs=opus', 'webm'],
    ['audio/mp4', 'mp4'],
    ['audio/ogg;codecs=opus', 'ogg'],
    ['audio/x-m4a', 'm4a'],
    ['audio/wav', 'wav'],
    ['', 'bin'],
  ])('%s -> %s', (mime, ext) => {
    expect(extensionFor(mime)).toBe(ext);
  });
});
