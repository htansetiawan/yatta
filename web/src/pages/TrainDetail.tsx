import {useCallback, useEffect, useRef, useState} from 'react';
import {Link, useNavigate, useParams} from 'react-router-dom';
import type {Training} from '../api/client';
import {api, call} from '../api/client';
import {FEATURE_LABEL} from '../components/renders';
import {
  fmtSeconds,
  PageHead,
  SectionLabel,
  store,
  timeAgo,
  usePoll,
  useToast,
} from '../components/ui';
import {DRAFT_KEY} from './create/draft';
import {featureLabels, lastEvent, Steps} from './Train';

interface FeatureOption {
  id: string;
  label: string;
  note: string;
  recommended: boolean;
}

const FEATURES: FeatureOption[] = [
  {
    id: 'esperanto',
    label: 'wav2vec2 · Esperanto',
    note: 'Best lip sync in our tests.',
    recommended: true,
  },
  {
    id: 'deepspeech',
    label: 'DeepSpeech',
    note: 'The original GaussianTalker choice. English-only.',
    recommended: false,
  },
  {
    id: 'hubert',
    label: 'HuBERT large',
    note: 'Close second on lip sync.',
    recommended: false,
  },
  {
    id: 'whisper',
    label: 'Whisper small',
    note: 'Weakest lip sync in our tests.',
    recommended: false,
  },
];

interface Square {
  x: number;
  y: number;
  size: number;
}

/** A face crop the server proposes for one training video. */
interface Crop extends Square {
  width: number;
  height: number;
  frames: string[];
  seconds: number;
  upload: string;
}

interface Progress {
  stage: string;
  iteration: number;
  total: number;
  remaining: string;
  overall: number;
}

export function TrainDetail() {
  const {id = ''} = useParams();
  const toast = useToast();
  const navigate = useNavigate();
  const [a, setA] = useState<Training | null>(null);
  const refresh = useCallback(
    () =>
      call(
        api.GET('/api/v1/trainings/{avatar_id}', {
          params: {path: {avatar_id: id}},
        }),
      )
        .then(setA)
        .catch(e => toast(e.message, true)),
    [id, toast],
  );
  useEffect(() => {
    refresh();
  }, [refresh]);
  usePoll(
    refresh,
    a?.state === 'framing' ? 4000 : 20000,
    a?.state === 'framing' || a?.state === 'training',
  );
  if (!a) return null;
  const head = (
    <PageHead
      kanji="学ぶ"
      title={a.name}
      lead={`Started ${timeAgo(a.created)}`}
      action={
        <Link className="btn ghost" to="/train">
          All trainings
        </Link>
      }
    />
  );
  if (a.state === 'framing') {
    return (
      <>
        {head}
        <Steps at={2} />
        <div className="card panel" style={{alignItems: 'center', padding: 56}}>
          <span className="spinner" />
          <p className="muted">Finding the face in each video…</p>
        </div>
      </>
    );
  }
  if (a.state === 'review') {
    return (
      <>
        {head}
        <Steps at={2} />
        <Review a={a} onDone={refresh} onDiscard={() => navigate('/train')} />
      </>
    );
  }
  const last = lastEvent(a) ?? '';
  const crops = (a.crops ?? []) as unknown as Crop[];
  const progress = a.progress as Record<string, Progress | null>;
  const retry = async () => {
    try {
      setA(
        await call(
          api.POST('/api/v1/trainings/{avatar_id}/retry', {
            params: {path: {avatar_id: id}},
          }),
        ),
      );
    } catch (e) {
      toast((e as Error).message, true);
    }
  };
  const openInCreate = () => {
    store.set(DRAFT_KEY, {
      ...store.get(DRAFT_KEY, {}),
      avatar: id,
      feature: a.ready_features[0],
    });
    navigate('/create');
  };
  return (
    <>
      {head}
      <Steps at={3} />
      <div className="two">
        <div className="card panel">
          {a.state === 'ready' && (
            <div className="notice ok">
              Ready: {featureLabels(a.ready_features)}.
            </div>
          )}
          {a.state === 'failed' && (
            <div className="notice err">{a.failure ?? 'Training stopped.'}</div>
          )}
          {last.startsWith('waiting for GPU') && (
            <div className="notice warn">
              Another project is using the GPU (
              {last.replace('waiting for GPU: ', '')}). Training resumes when it
              finishes.
            </div>
          )}
          {a.features.map(f => {
            const p = progress[f];
            const done = a.ready_features.includes(f);
            let state = 'Not started';
            if (done) {
              state = 'Ready';
            } else if (p) {
              state = `${p.stage} ${p.iteration.toLocaleString()}/${p.total.toLocaleString()} · ${p.remaining} left`;
            }
            return (
              <div key={f}>
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    marginBottom: 6,
                  }}
                >
                  <span className="strong">{FEATURE_LABEL[f] ?? f}</span>
                  <span className="small muted mono">{state}</span>
                </div>
                <div className="progress">
                  <span style={{width: `${done ? 100 : (p?.overall ?? 0)}%`}} />
                </div>
              </div>
            );
          })}
          <div>
            <SectionLabel label="Activity" />
            <div className="timeline">
              {[...(a.events ?? [])]
                .slice(-14)
                .reverse()
                .map(([t, m], i) => (
                  <div key={i} className={`tl-item${i === 0 ? ' last' : ''}`}>
                    <span className="mark" />
                    <span>{m}</span>
                    <span className="small faint mono">
                      {new Date(t).toLocaleString(undefined, {
                        month: 'short',
                        day: 'numeric',
                        hour: '2-digit',
                        minute: '2-digit',
                      })}
                    </span>
                  </div>
                ))}
            </div>
          </div>
          <div style={{display: 'flex', gap: 8}}>
            {a.state === 'failed' && (
              <button className="btn primary" onClick={retry}>
                Retry
              </button>
            )}
            {a.state === 'ready' && (
              <button className="btn primary" onClick={openInCreate}>
                Use in Create
              </button>
            )}
          </div>
        </div>
        <aside className="card panel">
          <h2>Framing</h2>
          {crops.map((c, i) => (
            <div key={i} className="crop-frame">
              <img alt="" src={`/media/training/${id}/${c.frames[1]}`} />
              <div className="crop-box" style={boxStyle(c)} />
            </div>
          ))}
        </aside>
      </div>
    </>
  );
}

/** Positions a crop square over its frame, in percent of the frame. */
function boxStyle(c: Square & {width: number; height: number}) {
  return {
    left: `${(c.x / c.width) * 100}%`,
    top: `${(c.y / c.height) * 100}%`,
    width: `${(c.size / c.width) * 100}%`,
    height: `${(c.size / c.height) * 100}%`,
  };
}

function clamp(value: number, max: number): number {
  return Math.round(Math.max(0, Math.min(max, value)));
}

interface Drag {
  index: number;
  startX: number;
  startY: number;
  cropX: number;
  cropY: number;
  /** Video pixels per screen pixel. */
  scale: number;
}

function Review({
  a,
  onDone,
  onDiscard,
}: {
  a: Training;
  onDone: () => void;
  onDiscard: () => void;
}) {
  const toast = useToast();
  const proposals = (a.crops ?? []) as unknown as Crop[];
  const [crops, setCrops] = useState<Square[]>(
    proposals.map(c => ({x: c.x, y: c.y, size: c.size})),
  );
  const [features, setFeatures] = useState<string[]>(['esperanto']);
  const drag = useRef<Drag | null>(null);
  const path = {params: {path: {avatar_id: a.id}}};
  const set = (i: number, patch: Partial<Square>) =>
    setCrops(cs => cs.map((c, k) => (k === i ? {...c, ...patch} : c)));
  const start = async () => {
    try {
      await call(
        api.POST('/api/v1/trainings/{avatar_id}/approve', {
          ...path,
          body: {crops, features},
        }),
      );
      onDone();
    } catch (e) {
      toast((e as Error).message, true);
    }
  };
  const discard = async () => {
    if (
      !confirm(
        'Discard this avatar? The framing and this training entry are removed.',
      )
    ) {
      return;
    }
    await call(api.DELETE('/api/v1/trainings/{avatar_id}', path));
    onDiscard();
  };
  const resize = (i: number, p: Crop, size: number) => {
    // Keep the square centred where it was.
    const c = crops[i];
    const cx = c.x + c.size / 2;
    const cy = c.y + c.size / 2;
    set(i, {
      size,
      x: clamp(cx - size / 2, p.width - size),
      y: clamp(cy - size / 2, p.height - size),
    });
  };
  return (
    <div className="two">
      <div className="card panel">
        <div>
          <h2>Check the framing</h2>
          <p className="small muted mt-4">
            The square becomes the training frame. Keep the whole head, some
            hair and the top of the shoulders inside it. Drag to move; the
            slider resizes.
          </p>
        </div>
        {proposals.map((p, i) => (
          <div key={i}>
            <SectionLabel label={`Video ${i + 1} · ${fmtSeconds(p.seconds)}`}>
              <button
                className="btn ghost sm"
                onClick={() => set(i, {x: p.x, y: p.y, size: p.size})}
              >
                Reset
              </button>
            </SectionLabel>
            <div className="cropper">
              {p.frames.map(f => (
                <div key={f} className="crop-frame">
                  <img alt="" src={`/media/training/${a.id}/${f}`} />
                  <div
                    className="crop-box"
                    style={boxStyle({...p, ...crops[i]})}
                    onPointerDown={e => {
                      e.preventDefault();
                      (e.target as HTMLElement).setPointerCapture(e.pointerId);
                      const frame = e.currentTarget
                        .parentElement as HTMLElement;
                      drag.current = {
                        index: i,
                        startX: e.clientX,
                        startY: e.clientY,
                        cropX: crops[i].x,
                        cropY: crops[i].y,
                        scale: p.width / frame.getBoundingClientRect().width,
                      };
                    }}
                    onPointerMove={e => {
                      const d = drag.current;
                      if (!d || d.index !== i) return;
                      const size = crops[i].size;
                      set(i, {
                        x: clamp(
                          d.cropX + (e.clientX - d.startX) * d.scale,
                          p.width - size,
                        ),
                        y: clamp(
                          d.cropY + (e.clientY - d.startY) * d.scale,
                          p.height - size,
                        ),
                      });
                    }}
                    onPointerUp={() => {
                      drag.current = null;
                    }}
                  />
                </div>
              ))}
            </div>
            <label className="label" style={{marginTop: 10}}>
              Size
              <input
                type="range"
                min={256}
                max={Math.min(p.width, p.height)}
                value={crops[i].size}
                onChange={e => resize(i, p, Number(e.target.value))}
              />
            </label>
          </div>
        ))}
      </div>
      <aside className="card panel">
        <h2>Speech models</h2>
        <p className="small muted">
          Each is a separate training run of about 4–5 hours.
        </p>
        {FEATURES.map(f => (
          <label key={f.id} className="feature-opt">
            <input
              type="checkbox"
              checked={features.includes(f.id)}
              onChange={e =>
                setFeatures(fs =>
                  e.target.checked ? [...fs, f.id] : fs.filter(x => x !== f.id),
                )
              }
            />
            <span>
              <span className="strong">{f.label}</span>{' '}
              {f.recommended && <span className="badge ink">Recommended</span>}
              <br />
              <span className="small muted">{f.note}</span>
            </span>
          </label>
        ))}
        <p className="small muted mono">
          {features.length
            ? `≈ 2 h preparation + ${features.length} × 4.5 h training`
            : 'Choose at least one model'}
        </p>
        <button
          className="btn primary"
          disabled={!features.length}
          onClick={start}
        >
          Start training
        </button>
        <button className="btn ghost danger" onClick={discard}>
          Discard
        </button>
      </aside>
    </div>
  );
}
