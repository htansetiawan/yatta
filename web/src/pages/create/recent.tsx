import {Link} from 'react-router-dom';
import type {Render} from '../../api/client';
import {api, call} from '../../api/client';
import {jobEngine, JobRow} from '../../components/renders';
import {fmtSeconds, icons, SectionLabel, useToast} from '../../components/ui';

const RECENT_COUNT = 6;

/**
 * The finished render in focus, with its player, download and share. Examples
 * (`locked`) can't be shared by a guest, so they have no Share button.
 */
export function FocusedRender({
  job,
  onShare,
}: {
  job: Render;
  onShare: () => void;
}) {
  return (
    <div className="result">
      <div className="player">
        <video
          key={job.id}
          src={job.video_url ?? ''}
          poster={job.poster_url ?? ''}
          controls
          playsInline
        />
      </div>
      <div className="result-info">
        <h2>{job.title}</h2>
        <p className="small muted">
          {job.avatar_name} · {jobEngine(job)} · {fmtSeconds(job.duration)}
        </p>
        <div className="result-actions">
          <a className="btn sm" href={job.video_url ?? ''} download>
            {icons.download}Download
          </a>
          {!job.locked && (
            <button className="btn sm" onClick={onShare}>
              {icons.share}Share
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

/** The latest renders. Examples a guest cannot change are `locked`. */
export function RecentRenders({
  renders,
  onPlay,
  onRetry,
  onDelete,
}: {
  renders: Render[];
  onPlay: (job: Render) => void;
  onRetry: (job: Render) => void;
  onDelete: (job: Render) => void;
}) {
  const toast = useToast();
  if (!renders.length) return null;
  const checkGpu = async () => {
    try {
      await call(api.POST('/api/v1/gpu/check'));
      toast('Checking the GPU now');
    } catch (e) {
      toast((e as Error).message, true);
    }
  };
  return (
    <section className="recent">
      <SectionLabel label="Recent" kanji="最近">
        <Link className="faint small" to="/library">
          See all
        </Link>
      </SectionLabel>
      <div className="card">
        {renders.slice(0, RECENT_COUNT).map(j => (
          <JobRow
            key={j.id}
            job={j}
            onPlay={() => onPlay(j)}
            onDelete={j.locked ? undefined : () => onDelete(j)}
            onRetry={j.locked ? undefined : () => onRetry(j)}
            onCheckGpu={checkGpu}
          />
        ))}
      </div>
    </section>
  );
}
