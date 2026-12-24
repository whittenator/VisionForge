import { useQuery } from '@tanstack/react-query';
import { useState, type ReactNode } from 'react';
import { Navigate, useLocation, useNavigate, useParams } from 'react-router';
import { Button, Field, Loaded, Problem } from '../components/ui';
import { get, post } from '../lib/api';
import { useAuth } from '../lib/auth';
import { useChange } from '../lib/queries';
import type { User } from '../lib/types';

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="flex min-h-dvh items-center justify-center p-4">
      <div className="w-full max-w-sm">
        <p className="mb-6 flex items-center justify-center gap-2 text-xl font-semibold">
          <img src="/icon.svg" alt="" className="size-8" /> VisionForge
        </p>
        <div className="card space-y-5">
          <h1 className="text-lg">{title}</h1>
          {children}
        </div>
      </div>
    </main>
  );
}

export function Login() {
  const { user, setUser } = useAuth();
  const from = (useLocation().state as { from?: string } | null)?.from ?? '/projects';
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const login = useChange(() => post<User>('/auth/login', { email, password }), [], setUser);
  if (user) return <Navigate to={from} replace />;
  return (
    <Card title="Sign in">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          login.mutate();
        }}
      >
        <Field label="Email">
          {(p) => (
            <input
              {...p}
              className="input"
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          )}
        </Field>
        <Field label="Password">
          {(p) => (
            <input
              {...p}
              className="input"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          )}
        </Field>
        <Problem error={login.error} />
        <Button type="submit" look="primary" className="w-full" busy={login.isPending}>
          Sign in
        </Button>
      </form>
      <p className="text-sm text-soft">
        No account or forgot your password? Ask your administrator for a link.
      </p>
    </Card>
  );
}

/** Opens an invitation or a password reset link. */
export function Join() {
  const { token = '' } = useParams();
  const { setUser } = useAuth();
  const navigate = useNavigate();
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const link = useQuery({
    queryKey: ['link', token],
    queryFn: () => get<{ email: string; kind: 'invite' | 'reset' }>(`/auth/links/${token}`),
    staleTime: Infinity,
  });
  const accept = useChange(
    () => post<User>(`/auth/links/${token}`, { name, password }),
    [],
    (user) => {
      setUser(user);
      void navigate('/projects', { replace: true });
    },
  );
  return (
    <Card title={link.data?.kind === 'reset' ? 'Choose a new password' : 'Create your account'}>
      <Loaded query={link}>
        {({ email, kind }) => (
          <form
            className="space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              accept.mutate();
            }}
          >
            <p className="text-sm text-soft">For {email}</p>
            {kind === 'invite' && (
              <Field label="Your name">
                {(p) => (
                  <input
                    {...p}
                    className="input"
                    autoComplete="name"
                    required
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                  />
                )}
              </Field>
            )}
            <Field label="Password" help="At least 10 characters. A few random words work well.">
              {(p) => (
                <input
                  {...p}
                  className="input"
                  type="password"
                  autoComplete="new-password"
                  minLength={10}
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              )}
            </Field>
            <Problem error={accept.error} />
            <Button type="submit" look="primary" className="w-full" busy={accept.isPending}>
              {kind === 'reset' ? 'Save password' : 'Create account'}
            </Button>
          </form>
        )}
      </Loaded>
    </Card>
  );
}
