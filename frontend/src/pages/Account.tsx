import { useState } from 'react';
import { Button, Field, Problem } from '../components/ui';
import { post } from '../lib/api';
import { useAuth } from '../lib/auth';
import { ROLES } from '../lib/format';
import { useChange } from '../lib/queries';

export function Account() {
  const { user } = useAuth();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const change = useChange(
    () => post('/auth/password', { current, new: next }),
    [],
    () => {
      setCurrent('');
      setNext('');
    },
  );
  if (!user) return null;
  return (
    <div className="max-w-lg space-y-6">
      <h1>Your account</h1>
      <div className="card text-sm">
        <p className="text-base font-medium">{user.name}</p>
        <p className="text-soft">{user.email}</p>
        <p className="mt-3">
          {ROLES[user.role].name}. {ROLES[user.role].help}.
        </p>
      </div>
      <form
        className="card space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          change.mutate();
        }}
      >
        <h2>Change password</h2>
        <input type="hidden" name="username" autoComplete="username" value={user.email} />
        <Field label="Current password">
          {(p) => (
            <input
              {...p}
              className="input"
              type="password"
              autoComplete="current-password"
              required
              value={current}
              onChange={(e) => setCurrent(e.target.value)}
            />
          )}
        </Field>
        <Field label="New password" help="At least 10 characters. Signs you out everywhere else.">
          {(p) => (
            <input
              {...p}
              className="input"
              type="password"
              autoComplete="new-password"
              minLength={10}
              required
              value={next}
              onChange={(e) => setNext(e.target.value)}
            />
          )}
        </Field>
        <Problem error={change.error} />
        {change.isSuccess && (
          <p role="status" className="text-sm text-good">
            Your password was changed.
          </p>
        )}
        <Button type="submit" look="primary" busy={change.isPending}>
          Change password
        </Button>
      </form>
    </div>
  );
}
