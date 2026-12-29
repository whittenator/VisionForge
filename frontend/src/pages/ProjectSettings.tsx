import { useQuery } from '@tanstack/react-query';
import { Trash2 } from 'lucide-react';
import { useState } from 'react';
import { useNavigate } from 'react-router';
import { Button, Confirm, DownloadLink, Field, Loaded, Problem, Progress } from '../components/ui';
import { del, get, patch, post } from '../lib/api';
import { useAuth } from '../lib/auth';
import { ago, plural } from '../lib/format';
import { isActive, useChange, useJob } from '../lib/queries';
import type { Job, LabelClass, ProjectDetail, Snapshot } from '../lib/types';
import { useShared } from './ProjectLayout';

export function ProjectSettings() {
  const { project } = useShared();
  const { can } = useAuth();
  if (!can('developer')) {
    return <p className="text-soft">Developers and administrators can change this project.</p>;
  }
  return (
    <div className="grid items-start gap-6 lg:grid-cols-2">
      <Classes project={project} />
      <Details key={project.id} project={project} />
      <Export project={project} />
      <Versions project={project} />
      <Delete project={project} />
    </div>
  );
}

function Classes({ project }: { project: ProjectDetail }) {
  const [name, setName] = useState('');
  const [removing, setRemoving] = useState<LabelClass | null>(null);
  const base = `/projects/${project.id}/classes`;
  const refresh = [['project', project.id]];
  const add = useChange(
    () => post(base, { name }),
    refresh,
    () => setName(''),
  );
  const change = useChange(
    ({ id, ...body }: { id: string; name?: string; color?: string }) =>
      patch(`${base}/${id}`, body),
    refresh,
  );
  const remove = useChange(
    (c: LabelClass) => del(`${base}/${c.id}`),
    refresh,
    () => setRemoving(null),
  );
  const uses = (c: LabelClass) => project.class_usage[c.id] ?? 0;
  return (
    <section className="card space-y-4" aria-labelledby="class-list">
      <div>
        <h2 id="class-list">Classes</h2>
        <p className="mt-1 text-sm text-soft">The things your model learns to recognize.</p>
      </div>
      <ul className="space-y-2">
        {project.classes.map((c) => (
          <li key={c.id} className="flex items-center gap-2">
            <input
              type="color"
              aria-label={`Color of ${c.name}`}
              className="h-9 w-10 shrink-0 cursor-pointer rounded bg-transparent"
              defaultValue={c.color}
              onBlur={(e) =>
                e.target.value !== c.color && change.mutate({ id: c.id, color: e.target.value })
              }
            />
            <input
              key={c.name}
              className="input"
              aria-label={`Name of ${c.name}`}
              defaultValue={c.name}
              maxLength={100}
              onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()}
              onBlur={(e) => {
                const next = e.target.value.trim();
                if (next && next !== c.name) change.mutate({ id: c.id, name: next });
                else e.target.value = c.name;
              }}
            />
            <span className="w-24 shrink-0 text-right text-sm text-soft">
              {plural(uses(c), 'label')}
            </span>
            <Button look="quiet" aria-label={`Delete ${c.name}`} onClick={() => setRemoving(c)}>
              <Trash2 size={16} aria-hidden />
            </Button>
          </li>
        ))}
      </ul>
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          add.mutate();
        }}
      >
        <input
          className="input"
          aria-label="New class"
          placeholder="New class"
          required
          maxLength={100}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <Button type="submit" busy={add.isPending}>
          Add
        </Button>
      </form>
      <Problem error={add.error ?? change.error} />
      {removing && (
        <Confirm
          title={`Delete the class ${removing.name}?`}
          action="Delete"
          busy={remove.isPending}
          error={remove.error}
          onConfirm={() => remove.mutate(removing)}
          onClose={() => setRemoving(null)}
        >
          {uses(removing) > 0
            ? `This also deletes ${plural(uses(removing), 'label')} that use it. It cannot be undone.`
            : 'No labels use it.'}
        </Confirm>
      )}
    </section>
  );
}

function Details({ project }: { project: ProjectDetail }) {
  const [name, setName] = useState(project.name);
  const [description, setDescription] = useState(project.description);
  const save = useChange(
    () => patch(`/projects/${project.id}`, { name, description }),
    [['project', project.id], ['projects']],
  );
  return (
    <form
      className="card space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <h2>Details</h2>
      <Field label="Name">
        {(p) => (
          <input
            {...p}
            className="input"
            required
            maxLength={200}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        )}
      </Field>
      <Field label="Description">
        {(p) => (
          <textarea
            {...p}
            className="input"
            rows={3}
            maxLength={5000}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        )}
      </Field>
      <Problem error={save.error} />
      <Button type="submit" busy={save.isPending}>
        {save.isSuccess && name === project.name ? 'Saved' : 'Save'}
      </Button>
    </form>
  );
}

function Export({ project }: { project: ProjectDetail }) {
  const formats =
    project.task === 'classify'
      ? [['folders', 'One folder per class']]
      : [
          ['coco', 'COCO'],
          ['yolo', 'YOLO (without points)'],
        ];
  const [format, setFormat] = useState(formats[0][0]);
  const [version, setVersion] = useState('');
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useJob(jobId).data;
  const versions = useVersions(project.id);
  const start = useChange(
    () => post<Job>(`/projects/${project.id}/export`, { format, snapshot_id: version || null }),
    [],
    (created) => setJobId(created.id),
  );
  const busy = start.isPending || isActive(job);
  return (
    <section className="card space-y-4" aria-labelledby="export">
      <div>
        <h2 id="export">Export images and labels</h2>
        <p className="mt-1 text-sm text-soft">A zip file with everything that is finished.</p>
      </div>
      <Field label="Format">
        {(p) => (
          <select
            {...p}
            className="input"
            value={format}
            onChange={(e) => setFormat(e.target.value)}
          >
            {formats.map(([value, name]) => (
              <option key={value} value={value}>
                {name}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label="Which images">
        {(p) => (
          <select
            {...p}
            className="input"
            value={version}
            onChange={(e) => setVersion(e.target.value)}
          >
            <option value="">As they are now</option>
            {versions.data?.map((v) => (
              <option key={v.id} value={v.id}>
                Version {v.number}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Problem error={start.error ?? (job?.status === 'failed' ? new Error(job.error) : null)} />
      {isActive(job) && <Progress value={job!.progress} label="Export progress" />}
      <div className="flex gap-2">
        <Button busy={busy} disabled={!project.images.labeled} onClick={() => start.mutate()}>
          {busy ? 'Preparing' : 'Prepare export'}
        </Button>
        {job?.status === 'succeeded' && (
          <DownloadLink href={`/api/projects/${project.id}/exports/${job.id}`}>
            Download zip
          </DownloadLink>
        )}
      </div>
    </section>
  );
}

const useVersions = (projectId: string) =>
  useQuery({
    queryKey: ['project', projectId, 'snapshots'],
    queryFn: () => get<Snapshot[]>(`/projects/${projectId}/snapshots`),
  });

function Versions({ project }: { project: ProjectDetail }) {
  const versions = useVersions(project.id);
  const refresh = [['project', project.id, 'snapshots']];
  const create = useChange(() => post(`/projects/${project.id}/snapshots`), refresh);
  const remove = useChange((id: string) => del(`/projects/${project.id}/snapshots/${id}`), refresh);
  return (
    <section className="card space-y-4" aria-labelledby="versions">
      <div>
        <h2 id="versions">Versions</h2>
        <p className="mt-1 text-sm text-soft">
          Every training run uses a frozen copy of the images and labels, so results can always be
          traced back. You can also save one yourself.
        </p>
      </div>
      <Loaded query={versions}>
        {(rows) => (
          <ul className="space-y-1 text-sm">
            {rows.map((v) => (
              <li key={v.id} className="flex items-center justify-between gap-2">
                <span>
                  Version {v.number}: {plural(v.counts.images, 'image')},{' '}
                  {plural(v.counts.labels, 'label')}, {ago(v.created_at)}
                </span>
                <Button
                  look="quiet"
                  aria-label={`Delete version ${v.number}`}
                  onClick={() => remove.mutate(v.id)}
                >
                  <Trash2 size={16} aria-hidden />
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Loaded>
      <Problem error={create.error ?? remove.error} />
      <Button busy={create.isPending} onClick={() => create.mutate()}>
        Save a version now
      </Button>
    </section>
  );
}

function Delete({ project }: { project: ProjectDetail }) {
  const navigate = useNavigate();
  const [asking, setAsking] = useState(false);
  const [typed, setTyped] = useState('');
  const remove = useChange(
    () => del(`/projects/${project.id}`),
    [['projects']],
    () => void navigate('/projects'),
  );
  return (
    <section className="card space-y-4" aria-labelledby="delete">
      <div>
        <h2 id="delete">Delete project</h2>
        <p className="mt-1 text-sm text-soft">
          Removes all images, labels, models and results for good.
        </p>
      </div>
      {asking ? (
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            remove.mutate();
          }}
        >
          <Field label={`Type ${project.name} to confirm`}>
            {(p) => (
              <input
                {...p}
                className="input"
                value={typed}
                onChange={(e) => setTyped(e.target.value)}
              />
            )}
          </Field>
          <Problem error={remove.error} />
          <div className="flex gap-2">
            <Button
              type="submit"
              look="danger"
              busy={remove.isPending}
              disabled={typed.trim() !== project.name}
            >
              Delete for good
            </Button>
            <Button onClick={() => setAsking(false)}>Cancel</Button>
          </div>
        </form>
      ) : (
        <Button look="danger" onClick={() => setAsking(true)}>
          Delete this project
        </Button>
      )}
    </section>
  );
}
