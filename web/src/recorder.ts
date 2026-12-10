import {useCallback, useEffect, useRef, useState} from 'react';

export interface Recorder {
  /** Whether the microphone is recording. */
  recording: boolean;
  /** Seconds since the recording started, updated four times a second. */
  seconds: number;
  /**
   * Starts a recording, or stops the one in progress. Rejects when there is no
   * microphone or the browser denies access to it.
   */
  toggle: () => Promise<void>;
}

interface Take {
  recorder: MediaRecorder;
  discard: boolean;
}

/**
 * Records audio from the microphone. Each finished recording is passed to
 * `onRecorded` as a file named `fileName`.
 */
export function useRecorder(
  fileName: string,
  onRecorded: (file: File) => void,
): Recorder {
  const [recording, setRecording] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const take = useRef<Take | null>(null);
  const latest = useRef(onRecorded);
  useEffect(() => {
    latest.current = onRecorded;
  });

  // Leaving mid-recording drops the take and releases the microphone.
  useEffect(
    () => () => {
      const running = take.current;
      if (running?.recorder.state !== 'recording') return;
      running.discard = true;
      running.recorder.stop();
    },
    [],
  );

  const toggle = useCallback(async () => {
    if (take.current?.recorder.state === 'recording') {
      take.current.recorder.stop();
      return;
    }
    const stream = await navigator.mediaDevices.getUserMedia({audio: true});
    const recorder = new MediaRecorder(stream);
    const current: Take = {recorder, discard: false};
    take.current = current;
    const chunks: Blob[] = [];
    const started = Date.now();
    const tick = window.setInterval(
      () => setSeconds((Date.now() - started) / 1000),
      250,
    );
    recorder.ondataavailable = e => chunks.push(e.data);
    recorder.onstop = () => {
      window.clearInterval(tick);
      for (const track of stream.getTracks()) track.stop();
      if (current.discard) return;
      setRecording(false);
      const type = recorder.mimeType || 'audio/webm';
      latest.current(new File([new Blob(chunks, {type})], fileName));
    };
    recorder.start();
    setSeconds(0);
    setRecording(true);
  }, [fileName]);

  return {recording, seconds, toggle};
}
