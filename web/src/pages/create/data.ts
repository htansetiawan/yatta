import {useCallback, useEffect, useRef, useState} from 'react';
import type {
  Avatar,
  Background,
  EngineInfo,
  Quick,
  Render,
  Status,
  VoiceCatalogue,
} from '../../api/client';
import {api, call} from '../../api/client';
import {isActive} from '../../components/renders';
import {usePoll, useToast} from '../../components/ui';

/** What Create offers to choose from, refreshed while some is preparing. */
export function useCatalogue() {
  const toast = useToast();
  const [avatars, setAvatars] = useState<Avatar[]>([]);
  const [engines, setEngines] = useState<EngineInfo[]>([]);
  const [voices, setVoices] = useState<VoiceCatalogue | null>(null);
  const [backgrounds, setBackgrounds] = useState<Background[]>([]);
  const [status, setStatus] = useState<Status | null>(null);
  // Quick avatars still preparing are not faces yet: Create lists them under
  // Face so a fresh upload doesn't look lost.
  const [preparing, setPreparing] = useState<Quick[]>([]);
  const preparingIds = useRef<string[]>([]);

  const refreshVoices = useCallback(
    () =>
      call(api.GET('/api/v1/voices'))
        .then(setVoices)
        .catch(() => {}),
    [],
  );
  const refreshPreparing = useCallback(
    () =>
      call(api.GET('/api/v1/quick'))
        .then(quick => {
          const now = quick.filter(q => q.state === 'preparing');
          const finished = preparingIds.current.some(
            id => !now.some(q => q.id === id),
          );
          if (finished) {
            call(api.GET('/api/v1/avatars'))
              .then(setAvatars)
              .catch(() => {});
          }
          preparingIds.current = now.map(q => q.id);
          setPreparing(now);
        })
        .catch(() => {}),
    [],
  );

  useEffect(() => {
    const report = (e: Error) => toast(e.message, true);
    call(api.GET('/api/v1/avatars')).then(setAvatars).catch(report);
    call(api.GET('/api/v1/engines')).then(setEngines).catch(report);
    call(api.GET('/api/v1/backgrounds'))
      .then(setBackgrounds)
      .catch(() => {});
    call(api.GET('/api/v1/status'))
      .then(setStatus)
      .catch(() => {});
    refreshVoices();
    refreshPreparing();
  }, [refreshPreparing, refreshVoices, toast]);
  usePoll(refreshPreparing, 5000, preparing.length > 0);
  usePoll(
    refreshVoices,
    5000,
    !!voices?.clone.some(v => v.state === 'preparing'),
  );

  return {
    avatars,
    engines,
    voices,
    refreshVoices,
    backgrounds,
    setBackgrounds,
    status,
    preparing,
  };
}

/** The user's renders, polled while any is in progress. */
export function useRenders() {
  const [renders, setRenders] = useState<Render[]>([]);
  const refresh = useCallback(
    () =>
      call(api.GET('/api/v1/renders'))
        .then(setRenders)
        .catch(() => {}),
    [],
  );
  useEffect(() => {
    refresh();
  }, [refresh]);
  usePoll(refresh, 3000, renders.some(isActive));
  return {renders, refresh};
}
