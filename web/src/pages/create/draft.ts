// The Create page's choices, kept in localStorage so they survive a reload.
// Avatars and Train write `avatar`, `feature` and `engine` here before
// opening Create.
import {useCallback, useState} from 'react';
import type {Avatar, EngineInfo} from '../../api/client';
import {store} from '../../components/ui';

export type Mode = 'text' | 'upload' | 'record';
export type Provider = 'clone' | 'kokoro' | 'elevenlabs' | 'mms';
export type Bg =
  | {type: 'original'}
  | {type: 'color'; value: string}
  | {type: 'image'; upload: string};

export interface Draft {
  mode: Mode;
  text: string;
  provider: Provider;
  voice: string;
  engine: string;
  avatar?: string;
  feature?: string;
  background: Bg;
}

/** Audio uploaded or recorded to drive the lips instead of a script. */
export interface AudioUpload {
  id: string;
  name: string;
  seconds: number;
}

export const DRAFT_KEY = 'create';

const DEFAULT_DRAFT: Draft = {
  mode: 'text',
  text: '',
  provider: 'kokoro',
  voice: 'am_michael',
  engine: 'latentsync',
  background: {type: 'original'},
};

/** The saved draft and a function that updates and saves part of it. */
export function useDraft(): [Draft, (patch: Partial<Draft>) => void] {
  const [draft, setDraft] = useState<Draft>(() => ({
    ...DEFAULT_DRAFT,
    ...store.get<Partial<Draft>>(DRAFT_KEY, {}),
  }));
  const update = useCallback(
    (patch: Partial<Draft>) =>
      setDraft(d => {
        const next = {...d, ...patch};
        store.set(DRAFT_KEY, next);
        return next;
      }),
    [],
  );
  return [draft, update];
}

/** Whether `engine` can render `avatar`; any fits before engines load. */
export function canRender(avatar: Avatar, engine?: EngineInfo): boolean {
  return !engine || avatar.engines.includes(engine.id);
}
