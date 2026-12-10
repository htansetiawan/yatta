import {useCallback, useEffect, useRef, useState} from 'react';
import {Link, useNavigate} from 'react-router-dom';
import type {Quick, Training} from '../api/client';
import {api, call, uploadFile} from '../api/client';
import {FEATURE_LABEL} from '../components/renders';
import {
  chipColor,
  fmtSeconds,
  PageHead,
  timeAgo,
  usePoll,
  useToast,
} from '../components/ui';
import {useIsGuest} from '../session';

const TRAIN_STATE: Record<string, string> = {
  framing: 'Framing',
  review: 'Review framing',
  training: 'Training',
  ready: 'Ready',
  failed: 'Failed',
};

const CONSENT = 'This is me, or this person agreed to an avatar.';

export function featureLabels(features: string[]): string {
  return features.map(f => FEATURE_LABEL[f] ?? f).join(', ');
}

export function Steps({at}: {at: number}) {
  return (
    <div className="steps">
      {['Upload', 'Frame', 'Train'].map((s, i) => (
        <span key={s} style={{display: 'flex', alignItems: 'center', gap: 10}}>
          {i > 0 && <i />}
          <span className={i + 1 <= at ? 'on' : ''}>
            {i + 1} · {s}
          </span>
        </span>
      ))}
    </div>
  );
}

interface PickedFile {
  /** Identifies the entry while it uploads. */
  key: number;
  name: string;
  size: number;
  progress: number;
  id?: string;
  seconds?: number;
  error?: string;
}

export function Train() {
  const toast = useToast();
  const navigate = useNavigate();
  const guest = useIsGuest();
  const [list, setList] = useState<Training[]>([]);
  const [name, setName] = useState('');
  const [files, setFiles] = useState<PickedFile[]>([]);
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const nextKey = useRef(0);
  useEffect(() => {
    call(api.GET('/api/v1/trainings'))
      .then(setList)
      .catch(() => {});
  }, []);
  const uploading = files.some(f => !f.id && !f.error);
  const add = async (picked: File[]) => {
    for (const f of picked) {
      const key = nextKey.current++;
      const patch = (change: Partial<PickedFile>) =>
        setFiles(fs => fs.map(x => (x.key === key ? {...x, ...change} : x)));
      setFiles(fs => [...fs, {key, name: f.name, size: f.size, progress: 0}]);
      try {
        const rec = await uploadFile(f, 'video', progress => patch({progress}));
        patch({id: rec.id, seconds: rec.seconds ?? 0});
      } catch (e) {
        patch({error: (e as Error).message});
      }
    }
  };
  const start = async () => {
    setBusy(true);
    try {
      const uploads = files.flatMap(f => (f.id ? [f.id] : []));
      const a = await call(
        api.POST('/api/v1/trainings', {body: {name, uploads, consent}}),
      );
      navigate(`/train/${a.id}`);
    } catch (e) {
      toast((e as Error).message, true);
      setBusy(false);
    }
  };
  if (guest) {
    return (
      <>
        <PageHead
          kanji="学ぶ"
          title="New avatar"
          lead="A Quick avatar of you is ready in about a minute, with no training."
        />
        <QuickCard />
        <p className="small muted" style={{marginTop: 18}}>
          Training a 3D avatar for the Fast engine takes about four hours of GPU
          time, so it is turned off for guests. The author's 3D avatar is on the
          Avatars page.
        </p>
      </>
    );
  }
  return (
    <>
      <PageHead
        kanji="学ぶ"
        title="New avatar"
        lead="A Quick avatar is ready in about a minute. A trained avatar takes hours but also works on the Fast engine."
      />
      <QuickCard />
      <h2 style={{margin: '34px 0 12px'}}>Train an avatar</h2>
      <Steps at={1} />
      <div className="two">
        <div className="card panel">
          <label className="label">
            Avatar name
            <input
              className="input"
              placeholder="e.g. Sam, studio light"
              value={name}
              onChange={e => setName(e.target.value)}
            />
          </label>
          <label
            className="dropzone"
            onDragOver={e => e.preventDefault()}
            onDrop={e => {
              e.preventDefault();
              add([...e.dataTransfer.files]);
            }}
          >
            <input
              type="file"
              accept="video/*"
              multiple
              hidden
              onChange={e => add([...(e.target.files ?? [])])}
            />
            <strong>Drop video files</strong> or click to browse
            <br />
            <span className="small faint">
              MOV or MP4 · 3–6 minutes · several clips are joined
            </span>
          </label>
          {files.length > 0 && (
            <div className="file-list">
              {files.map(f => (
                <div key={f.key} className="file-item">
                  <div className="grow">
                    <div className="strong">{f.name}</div>
                    {f.error ? (
                      <div className="small error-text">{f.error}</div>
                    ) : f.id ? (
                      <div className="small muted">
                        {fmtSeconds(f.seconds)} · uploaded
                      </div>
                    ) : (
                      <div className="progress">
                        <span
                          style={{width: `${Math.round(f.progress * 100)}%`}}
                        />
                      </div>
                    )}
                  </div>
                  <span className="small muted mono">
                    {(f.size / 1e9).toFixed(2)} GB
                  </span>
                </div>
              ))}
            </div>
          )}
          <label className="check">
            <input
              type="checkbox"
              checked={consent}
              onChange={e => setConsent(e.target.checked)}
            />
            {CONSENT}
          </label>
          <div className="row-end">
            <button
              className="btn primary"
              disabled={!files.some(f => f.id) || !consent || uploading || busy}
              onClick={start}
            >
              Continue
            </button>
          </div>
        </div>
        <aside className="card panel">
          <h2>Recording tips</h2>
          <ul className="tips">
            <li>3–6 minutes of natural talking, face to camera.</li>
            <li>Phone on a stand at eye level; keep the frame steady.</li>
            <li>One room and even light.</li>
            <li>No sunglasses, captions or hands in front of the face.</li>
            <li>Clothes and hair are baked into the avatar.</li>
          </ul>
        </aside>
      </div>
      {list.length > 0 && (
        <>
          <h2 style={{margin: '36px 0 12px'}}>Your trainings</h2>
          <div className="card">
            {list.map(a => (
              <Link key={a.id} className="job-row" to={`/train/${a.id}`}>
                <span className="chip" style={{background: chipColor(a.id)}}>
                  {a.name[0] ?? 'A'}
                </span>
                <div className="grow">
                  <div className="title">{a.name}</div>
                  <div className="small muted">
                    {timeAgo(a.created)} · {summary(a)}
                  </div>
                </div>
                <span className={`badge ${trainingBadge(a.state)}`}>
                  {TRAIN_STATE[a.state] ?? a.state}
                </span>
              </Link>
            ))}
          </div>
        </>
      )}
    </>
  );
}

function trainingBadge(state: Training['state']): string {
  if (state === 'ready') return 'ok';
  if (state === 'failed') return 'shu';
  if (state === 'review') return 'ink';
  return 'warn';
}

export function lastEvent(a: Training): string | undefined {
  return a.events?.[a.events.length - 1]?.[1];
}

function summary(a: Training): string {
  if (a.state === 'training') {
    const last = lastEvent(a);
    return last
      ? last.replace(/^waiting for GPU: /, 'Waiting for GPU · ')
      : 'Starting';
  }
  if (a.state === 'ready') return `${featureLabels(a.ready_features)} ready`;
  return a.failure ?? '';
}

// Camera default names (IMG_8913, VID_…, MOV_…) say nothing about the person.
const CAMERA_NAME = /^(IMG|VID|MOV|PXL|DSC|MVI)[_-]?\d+/i;

function QuickCard() {
  const toast = useToast();
  const [items, setItems] = useState<Quick[]>([]);
  const [name, setName] = useState('');
  const [upload, setUpload] = useState<string | null>(null);
  const [status, setStatus] = useState('');
  const [consent, setConsent] = useState(false);
  const refresh = useCallback(
    () =>
      call(api.GET('/api/v1/quick'))
        .then(setItems)
        .catch(() => {}),
    [],
  );
  useEffect(() => {
    refresh();
  }, [refresh]);
  usePoll(
    refresh,
    4000,
    items.some(q => q.state === 'preparing'),
  );
  const pick = async (f?: File) => {
    if (!f) return;
    setStatus('Uploading… 0%');
    try {
      const rec = await uploadFile(f, 'video', p =>
        setStatus(`Uploading… ${Math.round(p * 100)}%`),
      );
      setUpload(rec.id);
      setStatus(`${fmtSeconds(rec.seconds)} uploaded`);
      const stem = f.name.replace(/\.[^.]+$/, '');
      if (!name && !CAMERA_NAME.test(stem)) setName(stem);
    } catch (e) {
      setStatus((e as Error).message);
    }
  };
  const create = async () => {
    if (!upload) return;
    try {
      await call(api.POST('/api/v1/quick', {body: {name, upload, consent}}));
      setUpload(null);
      setName('');
      setStatus('');
      setConsent(false);
      toast('Creating the Quick avatar — about a minute');
      refresh();
    } catch (e) {
      toast((e as Error).message, true);
    }
  };
  return (
    <div className="card panel">
      <div>
        <h2>
          Quick avatar{' '}
          <span className="badge shu" style={{marginLeft: 6}}>
            No training
          </span>
        </h2>
        <p className="small muted mt-4">
          Upload 15–60 seconds of someone talking to the camera; Yatta
          regenerates the mouth on this clip.
        </p>
      </div>
      <div
        style={{
          display: 'flex',
          gap: 10,
          flexWrap: 'wrap',
          alignItems: 'center',
        }}
      >
        <input
          className="input"
          style={{flex: '1 1 220px'}}
          placeholder="Name, e.g. Sam · garden"
          value={name}
          onChange={e => setName(e.target.value)}
        />
        <label className="btn sm">
          Choose video
          <input
            type="file"
            accept="video/*"
            hidden
            onChange={e => pick(e.target.files?.[0])}
          />
        </label>
        <span className="small muted">{status}</span>
      </div>
      <label className="check">
        <input
          type="checkbox"
          checked={consent}
          onChange={e => setConsent(e.target.checked)}
        />
        {CONSENT}
      </label>
      <div className="row-end">
        <button
          className="btn primary"
          disabled={!upload || !consent || !name.trim()}
          title={!name.trim() ? 'Give the avatar a name' : undefined}
          onClick={create}
        >
          Create Quick avatar
        </button>
      </div>
      {items.length > 0 && (
        <div className="file-list">
          {items.map(q => (
            <div key={q.id} className="file-item">
              <div className="grow">
                <div className="strong">{q.name}</div>
                <div className="small muted">{quickDetail(q)}</div>
              </div>
              <span className={`badge ${quickBadge(q.state)}`}>{q.state}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function quickDetail(q: Quick) {
  if (q.state === 'ready')
    return `${fmtSeconds(q.seconds)} clip · ready in Create`;
  if (q.state === 'failed') return q.detail;
  return q.detail || 'Preparing…';
}

function quickBadge(state: Quick['state']): string {
  if (state === 'ready') return 'ok';
  if (state === 'failed') return 'shu';
  return 'warn';
}
