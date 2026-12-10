import {useState} from 'react';
import {uploadFile} from '../../api/client';
import {fmtSeconds, icons, useToast} from '../../components/ui';
import {useRecorder} from '../../recorder';
import type {AudioUpload, Mode} from './draft';

const MODE_LABEL: Record<Mode, string> = {
  text: 'Text to speech',
  upload: 'Upload audio',
  record: 'Record',
};
const MODES: Mode[] = ['text', 'upload', 'record'];

// Typical speaking pace, for the length estimate under the script.
const WORDS_PER_SECOND = 2.6;

/** The script box (or audio upload or recording) with the Generate button. */
export function Composer({
  mode,
  text,
  maxChars,
  upload,
  busy,
  onModeChange,
  onTextChange,
  onUploadChange,
  onGenerate,
}: {
  mode: Mode;
  text: string;
  maxChars: number;
  upload: AudioUpload | null;
  busy: boolean;
  onModeChange: (mode: Mode) => void;
  onTextChange: (text: string) => void;
  onUploadChange: (upload: AudioUpload | null) => void;
  onGenerate: () => void;
}) {
  const words = text.trim() ? text.trim().split(/\s+/).length : 0;
  let summary = 'No audio yet';
  if (mode === 'text') {
    const length = `${text.length.toLocaleString()} / ${maxChars.toLocaleString()}`;
    summary = `${length} · ~${fmtSeconds(words / WORDS_PER_SECOND) || '0s'}`;
  } else if (upload) {
    summary = `${upload.name} · ${fmtSeconds(upload.seconds)}`;
  }
  return (
    <div className="card composer">
      <div className="tabs" role="tablist">
        {MODES.map(m => (
          <button
            key={m}
            className={`tab${mode === m ? ' active' : ''}`}
            onClick={() => onModeChange(m)}
          >
            {MODE_LABEL[m]}
          </button>
        ))}
      </div>
      {mode === 'text' && (
        <textarea
          value={text}
          maxLength={maxChars}
          placeholder="What should your avatar say?"
          aria-label="Script"
          onChange={e => onTextChange(e.target.value)}
        />
      )}
      {mode === 'upload' && (
        <UploadPane upload={upload} onChange={onUploadChange} />
      )}
      {mode === 'record' && (
        <RecordPane upload={upload} onChange={onUploadChange} />
      )}
      <div className="composer-foot">
        <span className="small muted mono">{summary}</span>
        <button className="btn shu lg" disabled={busy} onClick={onGenerate}>
          {icons.spark}Generate
        </button>
      </div>
    </div>
  );
}

interface PaneProps {
  upload: AudioUpload | null;
  onChange: (upload: AudioUpload | null) => void;
}

function UploadPane({upload, onChange}: PaneProps) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const accept = async (file?: File) => {
    if (!file) return;
    setBusy(true);
    try {
      const rec = await uploadFile(file, 'audio');
      onChange({id: rec.id, name: rec.name, seconds: rec.seconds ?? 0});
    } catch (e) {
      toast((e as Error).message, true);
    }
    setBusy(false);
  };
  return (
    <div className="composer-pane">
      {upload && (
        <div className="file-item">
          <div className="grow">
            <div className="strong">{upload.name}</div>
            <div className="small muted">
              {fmtSeconds(upload.seconds)} · drives the lips
            </div>
          </div>
          <button className="btn ghost sm" onClick={() => onChange(null)}>
            Remove
          </button>
        </div>
      )}
      <label
        className="dropzone"
        onDragOver={e => e.preventDefault()}
        onDrop={e => {
          e.preventDefault();
          accept(e.dataTransfer.files[0]);
        }}
      >
        <input
          type="file"
          accept="audio/*,video/*"
          hidden
          onChange={e => accept(e.target.files?.[0])}
        />
        {busy ? (
          <>
            <span className="spinner" style={{margin: '0 auto 8px'}} />
            Uploading…
          </>
        ) : (
          <>
            <strong>Drop an audio file</strong> or click to browse
            <br />
            <span className="small faint">
              WAV, MP3, M4A or a video with sound · up to 5 minutes
            </span>
          </>
        )}
      </label>
    </div>
  );
}

const RECORD_PROMPT = 'Tap to record yourself';

function recordedLabel(seconds?: number | null) {
  return `Recorded ${fmtSeconds(seconds)} · tap to record again`;
}

function RecordPane({upload, onChange}: PaneProps) {
  const toast = useToast();
  const [label, setLabel] = useState(
    upload ? recordedLabel(upload.seconds) : RECORD_PROMPT,
  );
  const recorder = useRecorder('recording.webm', async file => {
    setLabel('Uploading…');
    try {
      const rec = await uploadFile(file, 'audio');
      onChange({id: rec.id, name: file.name, seconds: rec.seconds ?? 0});
      setLabel(recordedLabel(rec.seconds));
    } catch (e) {
      toast((e as Error).message, true);
      setLabel(RECORD_PROMPT);
    }
  });
  const toggle = () =>
    recorder.toggle().catch(() => toast('Microphone not available', true));
  return (
    <div className="composer-pane" style={{textAlign: 'center'}}>
      <button
        className={`record-btn${recorder.recording ? ' on' : ''}`}
        onClick={toggle}
        aria-label="Record"
      >
        <span />
      </button>
      <div className="muted">
        {recorder.recording
          ? `Recording… ${fmtSeconds(recorder.seconds)} · tap to stop`
          : label}
      </div>
    </div>
  );
}
