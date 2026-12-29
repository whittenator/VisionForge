import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { CircleCheck, TriangleAlert, UserPlus } from 'lucide-react';
import { useState } from 'react';
import { NavLink, useParams } from 'react-router';
import { JobStatus } from '../components/JobStatus';
import { Badge, Button, CopyBox, Dialog, Field, Loaded, Problem } from '../components/ui';
import { del, get, patch, post } from '../lib/api';
import { useAuth } from '../lib/auth';
import { ago, percent, ROLES } from '../lib/format';
import { isActive, useChange } from '../lib/queries';
import type { Job, Role, SystemStatus, User } from '../lib/types';

const TABS = { people: 'People', system: 'System', activity: 'Activity' };

export function Admin() {
  const { tab = 'people' } = useParams();
  return (
    <div className="space-y-6">
      <h1>Settings</h1>
      <nav aria-label="Settings" className="flex gap-1 border-b border-line">
        {Object.entries(TABS).map(([key, name]) => (
          <NavLink
            key={key}
            to={key === 'people' ? '/settings' : `/settings/${key}`}
            end
            className="border-b-2 border-transparent px-4 py-2 text-soft hover:text-ink aria-[current=page]:border-accent aria-[current=page]:text-ink"
          >
            {name}
          </NavLink>
        ))}
      </nav>
      {tab === 'system' ? <System /> : tab === 'activity' ? <Activity /> : <People />}
    </div>
  );
}

interface Invite {
  id: string;
  email: string;
  role: Role;
  expires_at: string;
}

function People() {
  const { user: me } = useAuth();
  const [inviting, setInviting] = useState(false);
  const [link, setLink] = useState<{ title: string; url: string } | null>(null);
  const users = useQuery({ queryKey: ['users'], queryFn: () => get<User[]>('/users') });
  const invites = useQuery({ queryKey: ['invites'], queryFn: () => get<Invite[]>('/invites') });
  const change = useChange(
    ({ id, ...body }: { id: string; role?: Role; is_active?: boolean }) =>
      patch(`/users/${id}`, body),
    [['users']],
  );
  const reset = useChange(
    (u: User) => post<{ url: string }>(`/users/${u.id}/reset-link`),
    [],
    ({ url }, u) => setLink({ title: `Password link for ${u.name}`, url }),
  );
  const withdraw = useChange((id: string) => del(`/invites/${id}`), [['invites']]);
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-soft">Everyone who can sign in, and what they may do.</p>
        <Button look="primary" onClick={() => setInviting(true)}>
          <UserPlus size={16} aria-hidden /> Invite someone
        </Button>
      </div>
      <Problem error={change.error ?? reset.error ?? withdraw.error} />
      <Loaded query={users}>
        {(rows) => (
          <div className="overflow-x-auto rounded-lg border border-line bg-panel">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Role</th>
                  <th scope="col">Last signed in</th>
                  <th scope="col">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((u) => (
                  <tr key={u.id}>
                    <td>
                      <p className="font-medium">
                        {u.name} {u.id === me?.id && <span className="text-soft">(you)</span>}{' '}
                        {!u.is_active && <Badge>Disabled</Badge>}
                      </p>
                      <p className="text-soft">{u.email}</p>
                    </td>
                    <td>
                      <select
                        className="input w-auto"
                        aria-label={`Role of ${u.name}`}
                        value={u.role}
                        onChange={(e) => change.mutate({ id: u.id, role: e.target.value as Role })}
                      >
                        {Object.entries(ROLES).map(([value, r]) => (
                          <option key={value} value={value}>
                            {r.name}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>{ago(u.last_login_at)}</td>
                    <td>
                      <div className="flex justify-end gap-1">
                        <Button look="quiet" onClick={() => reset.mutate(u)}>
                          New password link
                        </Button>
                        {u.id !== me?.id && (
                          <Button
                            look="quiet"
                            onClick={() => change.mutate({ id: u.id, is_active: !u.is_active })}
                          >
                            {u.is_active ? 'Disable' : 'Enable'}
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Loaded>
      <dl className="grid gap-2 text-sm sm:grid-cols-2">
        {Object.values(ROLES).map((r) => (
          <div key={r.name}>
            <dt className="inline font-medium">{r.name}: </dt>
            <dd className="inline text-soft">{r.help}.</dd>
          </div>
        ))}
      </dl>
      {!!invites.data?.length && (
        <section aria-labelledby="open-invites">
          <h2 id="open-invites" className="mb-3">
            Open invitations
          </h2>
          <ul className="space-y-2">
            {invites.data.map((i) => (
              <li key={i.id} className="card flex flex-wrap items-center gap-3 py-3 text-sm">
                <span className="grow">
                  {i.email} as {ROLES[i.role].name}
                </span>
                <span className="text-soft">
                  valid until {new Date(i.expires_at).toLocaleString()}
                </span>
                <Button look="quiet" onClick={() => withdraw.mutate(i.id)}>
                  Withdraw
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {inviting && (
        <InviteForm
          onClose={() => setInviting(false)}
          onCreated={(url, email) => {
            setInviting(false);
            setLink({ title: `Invitation for ${email}`, url });
          }}
        />
      )}
      {link && (
        <Dialog title={link.title} onClose={() => setLink(null)}>
          <div className="space-y-4">
            <p>Send this link to them. It works once and is shown only now.</p>
            <CopyBox label="Link" text={link.url} />
          </div>
        </Dialog>
      )}
    </div>
  );
}

function InviteForm({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (url: string, email: string) => void;
}) {
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<Role>('annotator');
  const invite = useChange(
    () => post<{ url: string }>('/invites', { email, role }),
    [['invites']],
    ({ url }) => onCreated(url, email),
  );
  return (
    <Dialog title="Invite someone" onClose={onClose}>
      <form
        className="space-y-5"
        onSubmit={(e) => {
          e.preventDefault();
          invite.mutate();
        }}
      >
        <Field label="Email">
          {(p) => (
            <input
              {...p}
              className="input"
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          )}
        </Field>
        <Field label="Role" help={`${ROLES[role].help}.`}>
          {(p) => (
            <select
              {...p}
              className="input"
              value={role}
              onChange={(e) => setRole(e.target.value as Role)}
            >
              {Object.entries(ROLES).map(([value, r]) => (
                <option key={value} value={value}>
                  {r.name}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Problem error={invite.error} />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" look="primary" busy={invite.isPending}>
            Create link
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function System() {
  const system = useQuery({
    queryKey: ['system'],
    queryFn: () => get<SystemStatus>('/system'),
    refetchInterval: 10_000,
  });
  const jobs = useQuery({
    queryKey: ['jobs'],
    queryFn: () => get<Job[]>('/jobs?limit=50'),
    refetchInterval: 5000,
  });
  const cancel = useChange((id: string) => post(`/jobs/${id}/cancel`), [['jobs']]);
  const retry = useChange((id: string) => post(`/jobs/${id}/retry`), [['jobs']]);
  return (
    <div className="space-y-6">
      <Loaded query={system}>
        {(s) => (
          <>
            {s.alerts.length ? (
              <ul className="space-y-2">
                {s.alerts.map((a) => (
                  <li
                    key={a}
                    className="flex items-center gap-3 rounded-md border border-warn/60 bg-warn/5 px-4 py-3"
                  >
                    <TriangleAlert size={18} className="shrink-0 text-warn" aria-hidden /> {a}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="flex items-center gap-3 rounded-md border border-good/50 px-4 py-3">
                <CircleCheck size={18} className="text-good" aria-hidden /> Everything is working.
              </p>
            )}
            <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {[
                ['Workers online', `${s.workers_online} of ${s.workers_total}`],
                ['Jobs waiting', String(s.queued_jobs)],
                ['Disk used', percent(s.disk_used)],
                ['Last backup', ago(s.last_backup)],
              ].map(([name, value]) => (
                <div key={name} className="card">
                  <dt className="text-sm text-soft">{name}</dt>
                  <dd className="mt-1 text-xl font-semibold">{value}</dd>
                </div>
              ))}
            </dl>
          </>
        )}
      </Loaded>
      <section aria-labelledby="jobs">
        <h2 id="jobs" className="mb-3">
          Recent jobs
        </h2>
        <Problem error={cancel.error ?? retry.error} />
        <Loaded query={jobs}>
          {(rows) =>
            rows.length === 0 ? (
              <p className="text-soft">Nothing has run yet.</p>
            ) : (
              <div className="overflow-x-auto rounded-lg border border-line bg-panel">
                <table className="table">
                  <thead>
                    <tr>
                      <th scope="col">Job</th>
                      <th scope="col">Status</th>
                      <th scope="col">Worker</th>
                      <th scope="col">Started</th>
                      <th scope="col">
                        <span className="sr-only">Actions</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((j) => (
                      <tr key={j.id}>
                        <td>
                          {j.title}
                          {j.error && <p className="max-w-xl text-bad">{j.error}</p>}
                        </td>
                        <td>
                          <JobStatus job={j} />
                        </td>
                        <td>{j.worker ?? 'Server'}</td>
                        <td>{j.started_at ? ago(j.started_at) : 'Not yet'}</td>
                        <td className="text-right">
                          {isActive(j) && !j.cancel_requested && (
                            <Button look="quiet" onClick={() => cancel.mutate(j.id)}>
                              Stop
                            </Button>
                          )}
                          {(j.status === 'failed' || j.status === 'cancelled') && (
                            <Button look="quiet" onClick={() => retry.mutate(j.id)}>
                              Try again
                            </Button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          }
        </Loaded>
      </section>
      {system.data && <p className="text-sm text-soft">VisionForge {system.data.version}</p>}
    </div>
  );
}

interface Entry {
  id: number;
  at: string;
  actor: string;
  action: string;
  detail: string;
}

const ACTIONS: Record<string, string> = {
  'user.invite': 'Invited',
  'user.invite_withdraw': 'Withdrew the invitation for',
  'user.join': 'Joined',
  'user.role': 'Changed the role of',
  'user.disable': 'Disabled',
  'user.enable': 'Enabled',
  'user.reset_link': 'Created a password link for',
  'password.change': 'Changed their password',
  'password.reset': 'Set a new password',
  'project.create': 'Created the project',
  'project.delete': 'Deleted the project',
  'class.delete': 'Deleted the class',
  'model.delete': 'Deleted the model',
  'worker.add': 'Added the worker',
  'worker.enable': 'Switched on the worker',
  'worker.disable': 'Switched off the worker',
  'worker.new_token': 'Created a new install command for',
  'worker.remove': 'Removed the worker',
};

function Activity() {
  const log = useInfiniteQuery({
    queryKey: ['audit'],
    queryFn: ({ pageParam }) => get<Entry[]>(`/audit${pageParam ? `?before=${pageParam}` : ''}`),
    initialPageParam: 0,
    getNextPageParam: (last) => (last.length === 100 ? last.at(-1)!.id : undefined),
  });
  return (
    <div className="space-y-4">
      <p className="text-soft">Who changed people, projects, models and workers.</p>
      <Loaded query={log}>
        {({ pages }) => (
          <div className="overflow-x-auto rounded-lg border border-line bg-panel">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">When</th>
                  <th scope="col">Who</th>
                  <th scope="col">What</th>
                </tr>
              </thead>
              <tbody>
                {pages.flat().map((e) => (
                  <tr key={e.id}>
                    <td className="whitespace-nowrap">{new Date(e.at).toLocaleString()}</td>
                    <td>{e.actor}</td>
                    <td>
                      {ACTIONS[e.action] ?? e.action} {e.detail}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Loaded>
      {log.hasNextPage && (
        <Button busy={log.isFetchingNextPage} onClick={() => void log.fetchNextPage()}>
          Show older
        </Button>
      )}
    </div>
  );
}
