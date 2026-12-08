import {useEffect, useRef, useState} from 'react';
import {Link, useNavigate} from 'react-router-dom';
import type {Avatar} from '../api/client';
import {api, call} from '../api/client';
import {PageHead, store, useToast} from '../components/ui';
import type {Draft} from './create/draft';
import {DRAFT_KEY} from './create/draft';

const SOURCE = {
  experiment: 'Trained',
  studio: 'Trained in Yatta',
  quick: 'Quick avatar',
};

export function Avatars() {
  const toast = useToast();
  const navigate = useNavigate();
  const [avatars, setAvatars] = useState<Avatar[]>([]);
  useEffect(() => {
    call(api.GET('/api/v1/avatars'))
      .then(setAvatars)
      .catch(e => toast(e.message, true));
  }, [toast]);
  // Opens Create with this face, switching engine if the current one cannot
  // render it.
  const openInCreate = (a: Avatar) => {
    const draft = store.get<Partial<Draft>>(DRAFT_KEY, {});
    const keep = !draft.engine || a.engines.includes(draft.engine);
    store.set(DRAFT_KEY, {
      ...draft,
      avatar: a.id,
      feature: a.default_feature,
      ...(keep ? {} : {engine: a.engines[0]}),
    });
    if (!keep && a.engines[0]) {
      toast(`${a.name} uses a different engine; Create switched to it`);
    }
    navigate('/create');
  };
  return (
    <>
      <PageHead
        kanji="顔"
        title="Avatars"
        lead="Every face you can speak through. Hover to preview."
        action={
          <Link className="btn primary" to="/train">
            New avatar
          </Link>
        }
      />
      <div className="grid">
        {avatars.map(a => (
          <AvatarTile key={a.id} avatar={a} onUse={() => openInCreate(a)} />
        ))}
      </div>
    </>
  );
}

function AvatarTile({avatar: a, onUse}: {avatar: Avatar; onUse: () => void}) {
  const v =
    a.variants.find(x => x.feature === a.default_feature) ?? a.variants[0];
  const video = useRef<HTMLVideoElement>(null);
  const [ready, setReady] = useState(false);
  const metrics = v.metrics as {face_psnr?: number; face_lpips?: number};
  return (
    <article
      className="card tile"
      onMouseEnter={() =>
        video.current
          ?.play()
          .then(() => setReady(true))
          .catch(() => {})
      }
      onMouseLeave={() => {
        video.current?.pause();
        setReady(false);
      }}
    >
      <div className="media">
        <img alt="" src={v.poster_url ?? ''} />
        {v.preview_url && (
          <video
            ref={video}
            className={ready ? 'ready' : ''}
            muted
            loop
            playsInline
            preload="none"
            src={v.preview_url}
          />
        )}
        <span className="overlay-badge badge">{SOURCE[a.source]}</span>
      </div>
      <div className="body">
        <h2>
          {a.name}
          {a.edition ? ` ${a.edition}` : ''}
        </h2>
        <p className="small muted">{a.summary}</p>
        {metrics.face_psnr ? (
          <div className="stats">
            <span>
              Face PSNR{' '}
              <b className="mono">{metrics.face_psnr.toFixed(1)} dB</b>
            </span>
            {metrics.face_lpips ? (
              <span>
                LPIPS <b className="mono">{metrics.face_lpips.toFixed(3)}</b>
              </span>
            ) : null}
          </div>
        ) : null}
        {a.source !== 'quick' && (
          <div className="chips">
            {a.variants.map(x => (
              <span
                key={x.feature}
                className={`badge${x.feature === a.default_feature ? ' ink' : ''}`}
              >
                {x.label}
              </span>
            ))}
          </div>
        )}
        <div className="actions">
          <button className="btn sm primary" onClick={onUse}>
            Use in Create
          </button>
        </div>
      </div>
    </article>
  );
}
