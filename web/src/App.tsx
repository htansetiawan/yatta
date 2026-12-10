import {useCallback, useEffect, useState} from 'react';
import {Navigate, NavLink, Route, Routes} from 'react-router-dom';
import type {Session, Status} from './api/client';
import {api, call} from './api/client';
import {Seal, usePoll} from './components/ui';
import {Avatars} from './pages/Avatars';
import {Create} from './pages/Create';
import {Landing} from './pages/Landing';
import {Library} from './pages/Library';
import {Train} from './pages/Train';
import {TrainDetail} from './pages/TrainDetail';
import {Voices} from './pages/Voices';
import {SessionContext} from './session';

const NAV = [
  {
    to: '/create',
    label: 'Create',
    kanji: '作る',
    icon: (
      <path d="M4 15.5V16h.5L14 6.5 13.5 6 4 15.5zM12.8 4.7l2.5 2.5 1.2-1.2a1 1 0 000-1.4l-1.1-1.1a1 1 0 00-1.4 0l-1.2 1.2z" />
    ),
  },
  {
    to: '/avatars',
    label: 'Avatars',
    kanji: '顔',
    icon: (
      <>
        <circle cx="10" cy="7" r="3.2" />
        <path d="M3.5 17c.8-3.4 3.3-5 6.5-5s5.7 1.6 6.5 5" />
      </>
    ),
  },
  {
    to: '/voices',
    label: 'Voices',
    kanji: '声',
    icon: <path d="M10 3v14M6.5 6.5v7M3 9v2M13.5 6.5v7M17 9v2" />,
  },
  {
    to: '/train',
    label: 'Train',
    kanji: '学ぶ',
    icon: (
      <path d="M10 13V3.5M6 7.5l4-4 4 4M3.5 13v2.5a1 1 0 001 1h11a1 1 0 001-1V13" />
    ),
  },
  {
    to: '/library',
    label: 'Library',
    kanji: '作品',
    icon: (
      <>
        <rect x="3" y="4" width="14" height="12" rx="2" />
        <path d="M8.5 7.8v4.4L12.2 10z" />
      </>
    ),
  },
];

export function App() {
  const [session, setSession] = useState<Session | null>(null);
  useEffect(() => {
    const signedOut = () => setSession({signed_in: false});
    call(api.GET('/api/v1/session')).then(setSession).catch(signedOut);
    window.addEventListener('yatta:signed-out', signedOut);
    return () => window.removeEventListener('yatta:signed-out', signedOut);
  }, []);
  if (session === null) return null;
  if (!session.signed_in) return <Landing onSignedIn={setSession} />;
  return (
    <SessionContext.Provider value={session}>
      <div className="shell">
        <Sidebar onSignOut={() => setSession({signed_in: false})} />
        <main className="main">
          {session.role === 'guest' && <GuestNote />}
          <Routes>
            <Route path="/" element={<Navigate to="/create" replace />} />
            <Route path="/create" element={<Create />} />
            <Route path="/avatars" element={<Avatars />} />
            <Route path="/voices" element={<Voices />} />
            <Route path="/train" element={<Train />} />
            <Route path="/train/:id" element={<TrainDetail />} />
            <Route path="/library" element={<Library />} />
            <Route path="*" element={<Navigate to="/create" replace />} />
          </Routes>
        </main>
      </div>
    </SessionContext.Provider>
  );
}

/** Shown to reviewers signed in with the guest key. */
function GuestNote() {
  return (
    <p className="guest-note small">
      Guest access. The avatars, voices and example videos here were chosen by
      the author. You can also make a Quick avatar and clone a voice of your
      own; other guests can see them. One GPU serves everyone, so renders wait
      their turn.
    </p>
  );
}

/** The GPU line in the sidebar: a coloured dot and a short label. */
function gpuSummary(status: Status | null): {dot: string; label: string} {
  if (!status) return {dot: 'dot', label: 'Checking GPU…'};
  const {gpu} = status;
  const foreign = gpu.processes.filter(p => !p.own);
  const own = gpu.processes.filter(p => p.own);
  // Labels read "project · script.py"; the sidebar names just the project.
  const project = foreign[0]?.label.split(' · ')[0];
  if (!gpu.available) return {dot: 'dot err', label: 'GPU unavailable'};
  if (foreign.length && gpu.foreign_busy) {
    return {dot: 'dot busy', label: `GPU busy · ${project}`};
  }
  if (own.length) return {dot: 'dot busy', label: 'Rendering'};
  return {
    dot: 'dot ok',
    label: foreign.length ? `GPU free · ${project} idle` : 'GPU idle',
  };
}

function Sidebar({onSignOut}: {onSignOut: () => void}) {
  const [status, setStatus] = useState<Status | null>(null);
  const refresh = useCallback(() => {
    call(api.GET('/api/v1/status'))
      .then(setStatus)
      .catch(() => {});
  }, []);
  useEffect(refresh, [refresh]);
  usePoll(refresh, 30000);
  const {dot, label} = gpuSummary(status);
  const bits = status
    ? [
        `${status.disk_free_gb} GB free`,
        ...(status.queue.active ? [`${status.queue.active} rendering`] : []),
        ...(status.training ? [`${status.training} training`] : []),
      ]
    : [];
  const signOut = async () => {
    await call(api.DELETE('/api/v1/session')).catch(() => {});
    onSignOut();
  };
  return (
    <aside className="sidebar">
      <NavLink to="/create" className="brand">
        <Seal size={32} />
        <span className="brand-text">
          <div className="brand-name">Yatta</div>
          <div className="brand-jp">やった</div>
        </span>
      </NavLink>
      <nav className="nav" aria-label="Yatta">
        {NAV.map(n => (
          <NavLink
            key={n.to}
            to={n.to}
            className={({isActive}) => (isActive ? 'active' : '')}
          >
            <svg viewBox="0 0 20 20">{n.icon}</svg>
            {n.label}
            <span className="kanji">{n.kanji}</span>
          </NavLink>
        ))}
      </nav>
      <div className="sidebar-foot">
        <div className="sys">
          <span className={dot} />
          {label}
        </div>
        <div className="sys-sub">{bits.join(' · ')}</div>
        <button
          className="btn ghost sm"
          style={{marginTop: 10, marginLeft: -10}}
          onClick={signOut}
        >
          Sign out
        </button>
      </div>
    </aside>
  );
}
