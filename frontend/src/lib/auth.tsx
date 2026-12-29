import { useQuery, useQueryClient } from '@tanstack/react-query';
import { createContext, useContext, useEffect, type ReactNode } from 'react';
import { ApiError, get, post } from './api';
import type { Role, User } from './types';

const ORDER: Role[] = ['viewer', 'annotator', 'developer', 'admin'];

interface Auth {
  user: User | null;
  loading: boolean;
  error: Error | null;
  /** Whether the signed-in person may do what this role may do. */
  can: (role: Role) => boolean;
  setUser: (user: User | null) => void;
  signOut: () => Promise<void>;
}

const Context = createContext<Auth | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const client = useQueryClient();
  const me = useQuery({
    queryKey: ['me'],
    queryFn: () =>
      get<User>('/auth/me').catch((e: unknown) => {
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }),
    staleTime: Infinity,
  });
  const user = me.data ?? null;

  const setUser = (next: User | null) => {
    client.setQueryData(['me'], next);
    // Never show one person's data to the next.
    client.removeQueries({ predicate: (q) => q.queryKey[0] !== 'me' });
  };

  useEffect(() => {
    const expired = () => client.setQueryData(['me'], null);
    window.addEventListener('signed-out', expired);
    return () => window.removeEventListener('signed-out', expired);
  }, [client]);

  const value: Auth = {
    user,
    loading: me.isPending,
    error: me.error,
    can: (role) => !!user && ORDER.indexOf(user.role) >= ORDER.indexOf(role),
    setUser,
    signOut: async () => {
      await post('/auth/logout');
      setUser(null);
    },
  };
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function useAuth(): Auth {
  const auth = useContext(Context);
  if (!auth) throw new Error('useAuth needs an AuthProvider');
  return auth;
}
