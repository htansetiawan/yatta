import {useCallback, useEffect, useState} from 'react';
import type {VoiceCatalogue} from '../api/client';
import {api, call, uploadFile} from '../api/client';
import {
  chipColor,
  fmtSeconds,
  icons,
  Modal,
  PageHead,
  SectionLabel,
  usePoll,
  useToast,
} from '../components/ui';
import {useRecorder} from '../recorder';

export function Voices() {
  const toast = useToast();
  const [voices, setVoices] = useState<VoiceCatalogue | null>(null);
  const [cloning, setCloning] = useState(false);
  const refresh = useCallback(
    () =>
      call(api.GET('/api/v1/voices'))
        .then(setVoices)
        .catch(e => toast(e.message, true)),
    [toast],
  );
  useEffect(() => {
    refresh();
  }, [refresh]);
  usePoll(refresh, 5000, !!voices?.clone.some(v => v.state === 'preparing'));
  const remove = async (id: string, name: string) => {
    if (!confirm(`Delete the cloned voice “${name}”?`)) return;
    await call(
      api.DELETE('/api/v1/voices/clones/{voice_id}', {
        params: {path: {voice_id: id}},
      }),
    );
    refresh();
  };
  const stock = [
    ['Kokoro', voices?.kokoro],
    ['ElevenLabs', voices?.elevenlabs],
    ['Meta MMS', voices?.mms],
  ] as const;
  return (
    <>
      <PageHead
        kanji="声"
        title="Voices"
        lead="Clone a voice from 10–15 seconds of speech, or use a stock voice."
        action={
          <button className="btn primary" onClick={() => setCloning(true)}>
            ＋ Clone a voice
          </button>
        }
      />
      <SectionLabel label="My voices" kanji="私の声">
        <span className="faint small">F5-TTS · runs on this server</span>
      </SectionLabel>
      {voices?.clone.length ? (
        <div
          className="grid"
          style={{
            gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))',
            marginBottom: 32,
          }}
        >
          {voices.clone.map(v => (
            <div key={v.id} className="card panel" style={{gap: 10}}>
              <div className="row">
                <span
                  className="chip"
                  style={{
                    background: chipColor(v.id),
                    width: 36,
                    height: 36,
                    fontSize: 16,
                  }}
                >
                  {v.name[0]}
                </span>
                <div className="grow" style={{flex: 1}}>
                  <h2>{v.name}</h2>
                  <div className="small muted">
                    {v.state === 'ready'
                      ? 'Ready'
                      : v.state === 'preparing'
                        ? 'Preparing…'
                        : v.detail}
                  </div>
                </div>
                {v.sample_url && (
                  <audio
                    src={v.sample_url}
                    controls
                    style={{width: 120, height: 32}}
                  />
                )}
              </div>
              {!v.locked && (
                <div>
                  <button
                    className="btn ghost sm danger"
                    onClick={() => remove(v.id, v.name)}
                  >
                    Delete
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      ) : (
        <div className="empty" style={{marginBottom: 32}}>
          <h2>No cloned voices yet</h2>
          <p>
            Record yourself for 10–15 seconds and Yatta speaks any script in
            your voice.
          </p>
        </div>
      )}
      <SectionLabel label="Stock voices" kanji="標準">
        <span className="faint small">
          {stock
            .filter(([, list]) => list?.length)
            .map(([name]) => name)
            .join(' · ')}
        </span>
      </SectionLabel>
      <div className="card">
        {stock
          .flatMap(([, list]) => list ?? [])
          .map(v => (
            <div key={v.id} className="job-row">
              <span className="chip" style={{background: chipColor(v.id)}}>
                {v.name[0]}
              </span>
              <div className="grow">
                <div className="title">{v.name}</div>
                <div className="small muted">
                  {[v.gender, v.accent, v.style].filter(Boolean).join(' · ')}
                </div>
              </div>
            </div>
          ))}
      </div>
      {cloning && (
        <CloneDialog
          onClose={() => {
            setCloning(false);
            refresh();
          }}
        />
      )}
    </>
  );
}

export function CloneDialog({onClose}: {onClose: (voiceId?: string) => void}) {
  const toast = useToast();
  const [name, setName] = useState('My voice');
  const [text, setText] = useState('');
  const [consent, setConsent] = useState(false);
  const [upload, setUpload] = useState<{id: string; seconds: number} | null>(
    null,
  );
  const [status, setStatus] = useState('Tap to record, or');
  const [busy, setBusy] = useState(false);
  const accept = async (file: File) => {
    setStatus('Uploading…');
    try {
      const rec = await uploadFile(file, 'audio');
      const s = rec.seconds ?? 0;
      setUpload({id: rec.id, seconds: s});
      let hint = '';
      if (s > 20) hint = ' · the first ~12 s are used';
      else if (s < 5) hint = ' · a bit short, 10 s is better';
      setStatus(`${fmtSeconds(s)} ready${hint}`);
    } catch (e) {
      setStatus((e as Error).message);
    }
  };
  const recorder = useRecorder('voice.webm', accept);
  const record = () =>
    recorder.toggle().catch(() => setStatus('Microphone not available'));
  const go = async () => {
    if (!upload) return;
    setBusy(true);
    try {
      const v = await call(
        api.POST('/api/v1/voices/clones', {
          body: {name, upload: upload.id, consent, text: text || null},
        }),
      );
      toast('Cloning the voice — about a minute');
      onClose(v.id);
    } catch (e) {
      toast((e as Error).message, true);
      setBusy(false);
    }
  };
  return (
    <Modal onClose={() => onClose()}>
      <div className="modal-body">
        <h2>Clone a voice</h2>
        <p className="small muted">
          Record or upload 10–15 seconds of clear speech in a quiet room, the
          way the voice should sound. Only clone your own voice, or a voice
          whose owner agreed.
        </p>
        <label className="label">
          Name
          <input
            className="input"
            value={name}
            maxLength={60}
            onChange={e => setName(e.target.value)}
          />
        </label>
        <div className="row">
          <button
            className={`record-btn${recorder.recording ? ' on' : ''}`}
            style={{width: 56, height: 56, margin: 0}}
            onClick={record}
            aria-label="Record"
          >
            <span />
          </button>
          <span className="small muted">
            {recorder.recording
              ? `Recording ${fmtSeconds(recorder.seconds)} · tap to stop`
              : status}
          </span>
          <label className="btn sm">
            {icons.download}Upload
            <input
              type="file"
              accept="audio/*,video/*"
              hidden
              onChange={e => {
                const file = e.target.files?.[0];
                if (file) accept(file);
              }}
            />
          </label>
        </div>
        <label className="label">
          What is said in the recording (optional; transcribed automatically)
          <textarea
            className="input"
            rows={2}
            value={text}
            onChange={e => setText(e.target.value)}
          />
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={consent}
            onChange={e => setConsent(e.target.checked)}
          />{' '}
          This is my voice, or the speaker agreed to be cloned.
        </label>
      </div>
      <div className="modal-actions">
        <button className="btn" onClick={() => onClose()}>
          Cancel
        </button>
        <button
          className="btn primary"
          disabled={!upload || !consent || busy}
          onClick={go}
        >
          Clone voice
        </button>
      </div>
    </Modal>
  );
}
