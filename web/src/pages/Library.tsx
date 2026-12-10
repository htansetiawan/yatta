import {useCallback, useEffect, useState} from 'react';
import {Link} from 'react-router-dom';
import type {Render} from '../api/client';
import {api, call} from '../api/client';
import {
  isActive,
  jobEngine,
  PlayModal,
  PublishModal,
  STATE_LABEL,
} from '../components/renders';
import {
  fmtSeconds,
  icons,
  PageHead,
  timeAgo,
  usePoll,
  useToast,
} from '../components/ui';
import {useIsGuest} from '../session';

export function Library() {
  const toast = useToast();
  const guest = useIsGuest();
  const [items, setItems] = useState<Render[]>([]);
  const [playing, setPlaying] = useState<Render | null>(null);
  const [sharing, setSharing] = useState<Render | null>(null);
  const refresh = useCallback(
    () =>
      call(api.GET('/api/v1/renders'))
        .then(setItems)
        .catch(e => toast(e.message, true)),
    [toast],
  );
  useEffect(() => {
    refresh();
  }, [refresh]);
  usePoll(refresh, 5000, items.some(isActive));
  const retry = async (job: Render) => {
    try {
      await call(
        api.POST('/api/v1/renders/{job_id}/retry', {
          params: {path: {job_id: job.id}},
        }),
      );
      refresh();
    } catch (e) {
      toast((e as Error).message, true);
    }
  };
  const remove = async (job: Render) => {
    if (
      job.state === 'done' &&
      !confirm('Delete this video? This cannot be undone.')
    ) {
      return;
    }
    try {
      await call(
        api.DELETE('/api/v1/renders/{job_id}', {
          params: {path: {job_id: job.id}},
        }),
      );
      refresh();
    } catch (e) {
      toast((e as Error).message, true);
    }
  };
  return (
    <>
      <PageHead
        kanji="作品"
        title="Library"
        lead={
          guest
            ? 'Your videos, then examples made by the author. Share your own videos with a link that plays anywhere.'
            : 'Everything you have made. Share a video to get a link that plays anywhere.'
        }
        action={
          <Link className="btn shu" to="/create">
            {icons.spark}New video
          </Link>
        }
      />
      {items.length ? (
        <div className="grid">
          {items.map(j => (
            <RenderTile
              key={j.id}
              job={j}
              onPlay={() => setPlaying(j)}
              onShare={() => setSharing(j)}
              onRetry={() => retry(j)}
              onDelete={() => remove(j)}
            />
          ))}
        </div>
      ) : (
        <div className="empty">
          <h2>Nothing yet</h2>
          <p>Write a script on Create and your videos collect here.</p>
          <p style={{marginTop: 16}}>
            <Link className="btn primary" to="/create">
              Make a video
            </Link>
          </p>
        </div>
      )}
      {playing && <PlayModal job={playing} onClose={() => setPlaying(null)} />}
      {sharing && (
        <PublishModal
          job={sharing}
          onClose={() => {
            setSharing(null);
            refresh();
          }}
        />
      )}
    </>
  );
}

/** A render in the grid. A guest sees the author's examples `locked`. */
function RenderTile({
  job: j,
  onPlay,
  onShare,
  onRetry,
  onDelete,
}: {
  job: Render;
  onPlay: () => void;
  onShare: () => void;
  onRetry: () => void;
  onDelete: () => void;
}) {
  let badge = null;
  if (j.locked) {
    badge = <span className="overlay-badge badge ink">Example</span>;
  } else if (j.watch_url) {
    badge = <span className="overlay-badge badge ok">Shared</span>;
  }
  return (
    <article className="card tile">
      <div className="media">
        {j.state === 'done' ? (
          <>
            <img alt="" src={j.poster_url ?? ''} />
            <button className="play-overlay" onClick={onPlay} aria-label="Play">
              {icons.bigPlay}
            </button>
          </>
        ) : (
          <div className="center fill">
            {j.state === 'failed' ? (
              <span className="badge shu">Failed</span>
            ) : (
              <span className="spinner" />
            )}
          </div>
        )}
        {badge}
      </div>
      <div className="body">
        <h2 className="clamp-2" title={j.title}>
          {j.title}
        </h2>
        <p className="small muted">
          {j.avatar_name} · {jobEngine(j)}
          <br />
          {timeAgo(j.created)}
          {j.duration ? ` · ${fmtSeconds(j.duration)}` : ''}
          {j.state !== 'done' ? ` · ${STATE_LABEL[j.state] ?? j.state}` : ''}
        </p>
        {j.state === 'failed' && <p className="small error-text">{j.detail}</p>}
        <div className="actions">
          {j.state === 'done' && (
            <>
              <a
                className="btn sm"
                href={j.video_url ?? ''}
                download
                aria-label="Download"
              >
                {icons.download}
              </a>
              {!j.locked && (
                <button className="btn sm" onClick={onShare}>
                  {icons.share}Share
                </button>
              )}
            </>
          )}
          {j.state === 'failed' && !j.locked && (
            <button className="btn sm" onClick={onRetry}>
              Retry
            </button>
          )}
          {!isActive(j) && !j.locked && (
            <button className="btn sm ghost danger" onClick={onDelete}>
              {icons.trash}Delete
            </button>
          )}
        </div>
      </div>
    </article>
  );
}
