import {
  createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode,
} from 'react';
import { api, setToken, setUnauthorizedHandler } from '@/api/client';
import type { LoginResponse } from '@/api/types';

const TOKEN_KEY = 'erp.token';
const USER_KEY = 'erp.user';

export type LinkState = 'nominal' | 'degraded' | 'unknown';

interface AuthValue {
  user: string | null;
  link: LinkState;
  signIn: (username: string, password: string) => Promise<void>;
  signOut: () => void;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  // sessionStorage, not localStorage: the token dies with the tab. An operations
  // console that silently keeps a session across browser restarts is a liability.
  const [user, setUser] = useState<string | null>(() => {
    // Seeded here rather than in an effect, and the distinction is not cosmetic:
    // effects run child-before-parent, so on a reload or a deep link the panes fired
    // their first request before this provider had handed the token to the transport.
    // That request came back 401 and signed the operator straight back out.
    setToken(sessionStorage.getItem(TOKEN_KEY) ?? '');
    return sessionStorage.getItem(USER_KEY);
  });
  const [link, setLink] = useState<LinkState>('unknown');

  const signOut = useCallback(() => {
    setToken('');
    sessionStorage.removeItem(TOKEN_KEY);
    sessionStorage.removeItem(USER_KEY);
    setUser(null);
    setLink('unknown');
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(signOut);
  }, [signOut]);

  const signIn = useCallback(async (username: string, password: string) => {
    const res = await api<LoginResponse>('/auth/login', {
      method: 'POST',
      body: { username, password },
    });
    setToken(res.token);
    sessionStorage.setItem(TOKEN_KEY, res.token);
    sessionStorage.setItem(USER_KEY, username);
    setUser(username);
  }, []);

  // Liveness of the whole path — browser, nginx, gateway, auth-service. Anything that
  // breaks in between shows as degraded rather than as six broken panes.
  useEffect(() => {
    if (!user) return;
    let alive = true;
    const probe = async () => {
      try {
        await api('/auth/validate');
        if (alive) setLink('nominal');
      } catch {
        if (alive) setLink('degraded');
      }
    };
    void probe();
    const id = window.setInterval(probe, 30_000);
    return () => { alive = false; window.clearInterval(id); };
  }, [user]);

  const value = useMemo<AuthValue>(() => ({ user, link, signIn, signOut }), [user, link, signIn, signOut]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
