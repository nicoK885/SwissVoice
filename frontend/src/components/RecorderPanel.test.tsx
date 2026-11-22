import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it } from 'vitest';
import { RecorderPanel } from './RecorderPanel';
import { useRecorder } from '../recorder/useRecorder';
import { FakeMediaRecorder, installMediaMocks } from '../test/mocks';

function Harness({ maxSeconds = 120 }: { maxSeconds?: number }) {
  const recorder = useRecorder(maxSeconds);
  return (
    <>
      <RecorderPanel recorder={recorder} maxSeconds={maxSeconds} disabled={false} />
      <output data-testid="status">{recorder.state.status}</output>
      {recorder.state.status === 'recorded' && (
        <output data-testid="filename">{recorder.state.audio.filename}</output>
      )}
    </>
  );
}

describe('RecorderPanel', () => {
  beforeEach(() => {
    installMediaMocks();
  });

  it('does not touch the microphone until the user taps record', () => {
    const { getUserMedia } = installMediaMocks();
    render(<Harness />);
    expect(getUserMedia).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Aufnahme starten' })).toBeEnabled();
  });

  it('records, stops and shows an audio preview', async () => {
    const user = userEvent.setup();
    const { getUserMedia, trackStop } = installMediaMocks();
    render(<Harness />);

    await user.click(screen.getByRole('button', { name: 'Aufnahme starten' }));
    expect(getUserMedia).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('status')).toHaveTextContent('recording');
    expect(screen.getByRole('button', { name: 'Aufnahme stoppen' })).toHaveAttribute('aria-pressed', 'true');
    expect(FakeMediaRecorder.instances[0]?.mimeType).toBe('audio/webm;codecs=opus');

    await user.click(screen.getByRole('button', { name: 'Aufnahme stoppen' }));
    expect(screen.getByTestId('status')).toHaveTextContent('recorded');
    expect(screen.getByTestId('preview')).toHaveAttribute('src', 'blob:fake-preview');
    expect(screen.getByTestId('filename')).toHaveTextContent('recording.webm');
    // The microphone is released as soon as recording stops.
    expect(trackStop).toHaveBeenCalled();
  });

  it('uses MP4 when only MP4 is supported (Safari)', async () => {
    const user = userEvent.setup();
    FakeMediaRecorder.supported = new Set(['audio/mp4']);
    render(<Harness />);
    await user.click(screen.getByRole('button', { name: 'Aufnahme starten' }));
    await user.click(screen.getByRole('button', { name: 'Aufnahme stoppen' }));
    expect(screen.getByTestId('filename')).toHaveTextContent('recording.mp4');
  });

  it('starts only one recording on a rapid double tap', async () => {
    const { getUserMedia } = installMediaMocks();
    render(<Harness />);
    const button = screen.getByRole('button', { name: 'Aufnahme starten' });
    await act(async () => {
      button.click();
      button.click();
    });
    expect(getUserMedia).toHaveBeenCalledTimes(1);
    expect(FakeMediaRecorder.instances).toHaveLength(1);
  });

  it('explains microphone permission denial', async () => {
    const user = userEvent.setup();
    installMediaMocks({ deny: 'NotAllowedError' });
    render(<Harness />);
    await user.click(screen.getByRole('button', { name: 'Aufnahme starten' }));
    expect(screen.getByRole('alert')).toHaveTextContent(/Microphone access was denied/);
    expect(screen.getByTestId('status')).toHaveTextContent('error');
  });

  it('reports a missing microphone', async () => {
    const user = userEvent.setup();
    installMediaMocks({ deny: 'NotFoundError' });
    render(<Harness />);
    await user.click(screen.getByRole('button', { name: 'Aufnahme starten' }));
    expect(screen.getByRole('alert')).toHaveTextContent(/No microphone was found/);
  });

  it('requires a secure context', async () => {
    const user = userEvent.setup();
    const { getUserMedia } = installMediaMocks();
    Object.defineProperty(window, 'isSecureContext', { configurable: true, value: false });
    render(<Harness />);
    await user.click(screen.getByRole('button', { name: 'Aufnahme starten' }));
    expect(screen.getByRole('alert')).toHaveTextContent(/HTTPS/);
    expect(getUserMedia).not.toHaveBeenCalled();
  });

  it('stops automatically at the maximum duration', async () => {
    const user = userEvent.setup();
    render(<Harness maxSeconds={0.3} />);
    await user.click(screen.getByRole('button', { name: 'Aufnahme starten' }));
    expect(await screen.findByTestId('preview', {}, { timeout: 2000 })).toBeInTheDocument();
  });

  it('accepts an uploaded file and can discard it', async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const file = new File(['RIFF'], 'sample.wav', { type: 'audio/wav' });
    await user.upload(screen.getByTestId('file-input'), file);
    expect(screen.getByText(/Datei: sample.wav/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Verwerfen' }));
    expect(screen.getByTestId('status')).toHaveTextContent('idle');
  });
});