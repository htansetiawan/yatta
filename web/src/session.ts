// The signed-in session. The owner sees everything; a guest (a reviewer,
// signed in with the guest key) sees the curated slice the server chooses
// (backend/yatta/showcase.py) and can change only what guests made.
import {createContext, useContext} from 'react';
import type {Session} from './api/client';

export const SessionContext = createContext<Session>({signed_in: false});

export function useSession(): Session {
  return useContext(SessionContext);
}

export function useIsGuest(): boolean {
  return useSession().role === 'guest';
}
