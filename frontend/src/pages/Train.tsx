import { useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { JobStatus } from '../components/JobStatus';
import { Button, Choices, Empty, Field, Loaded, Problem } from '../components/ui';
import { post } from '../lib/api';
import { useAuth } from '../lib/auth';
import { ago, duration, plural, SIZES } from '../lib/format';
import { useChange, useModels, useRuns, useWorkers } from '../lib/queries';
import type { Run } from '../lib/types';
import { useShared } from './ProjectLayout';

const OPTIONS = {
  epochs: { name: 'Passes over the images', min: 1, max: 1000, step: 1 },
  batch_size: { name: 'Images at a time (batch size)', min: 1, max: 256, step: 1 },
  learning_rate: { name: 'Learning rate', min: 0.000001, max: 1, step: 'any' },
  resolution: { name: 'Image size in pixels', min: 96, max: 1536, step: 1 },
  patience: { name: 'Stop after this many passes without progress', min: 1, max: 1000, step: 1 },
} as const;

export function Train() {
  const { project } = useShared();
  const { can } = useAuth();
  const runs = useRuns(project.id);
  const short = project.min_labeled - project.images.labeled;
  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      {can('developer') &&
        (short > 0 ? (
          <Empty title="Label a few more images first">
            Training needs at least {project.min_labeled} finished images. {short} to go.
          </Empty>
        ) : (
          <NewRun />
        ))}
      <section aria-labelledby="runs" className="space-y-3">
        <h2 id="runs">Training runs</h2>
        <Loaded query={runs}>
          {(rows) =>
            rows.length === 0 ? (
              <p className="text-soft">Nothing has been trained yet.</p>
            ) : (
              <ul className="space-y-2">
                {rows.map((r) => (
                  <li key={r.id}>
                    <Link
                      to={`/projects/${project.id}/runs/${r.id}`}
                      className="card flex flex-wrap items-center gap-x-4 gap-y-1 py-3 hover:border-field"
                    >
                      <span className="grow font-medium">{r.name}</span>
                      <JobStatus job={r.job} />
                      <span className="w-full text-sm text-soft">
                        {SIZES[r.config.size]?.name}, {plural(r.snapshot.counts.images, 'image')},{' '}
                        {ago(r.created_at)}
                        {r.job.started_at &&
                          `, took ${duration(r.job.started_at, r.job.finished_at)}`}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )
          }
        </Loaded>
      </section>
    </div>
  );
}

function NewRun() {
  const { project } = useShared();
  const navigate = useNavigate();
  const workers = useWorkers();
  const models = useModels(project.id);
  const [size, setSize] = useState('balanced');
  const [name, setName] = useState('');
  const [workerId, setWorkerId] = useState('');
  const [baseId, setBaseId] = useState('');
  const [options, setOptions] = useState<Record<string, string>>({});
  const start = useChange(
    () =>
      post<Run>(`/projects/${project.id}/runs`, {
        name,
        size,
        worker_id: workerId || null,
        base_model_id: baseId || null,
        options: Object.fromEntries(
          Object.entries(options)
            .filter(([, v]) => v !== '')
            .map(([k, v]) => [k, Number(v)]),
        ),
      }),
    [['project', project.id]],
    (run) => void navigate(`/projects/${project.id}/runs/${run.id}`),
  );
  const usable = (workers.data ?? []).filter((w) => w.enabled);
  const online = usable.filter((w) => w.online && (!workerId || w.id === workerId));
  return (
    <form
      className="card space-y-5"
      onSubmit={(e) => {
        e.preventDefault();
        start.mutate();
      }}
    >
      <div>
        <h2>Train a model</h2>
        <p className="mt-1 text-sm text-soft">
          Uses the {project.images.labeled.toLocaleString()} finished images. Some are kept aside to
          check the result fairly.
        </p>
      </div>
      <Choices
        label="What matters most?"
        value={size}
        onChange={setSize}
        options={Object.entries(SIZES).map(([value, s]) => ({ value, ...s }))}
      />
      {workers.data && online.length === 0 && (
        <p className="text-sm text-warn">
          No worker is online right now. Training will wait until one is.
        </p>
      )}
      {online.length > 0 && !online.some((w) => w.hardware.gpu_ready) && (
        <p className="text-sm text-warn">
          This will run without a GPU, which can take many hours. Add a GPU worker under Workers
          {size === 'fast' ? '.' : ', or choose Fast.'}
        </p>
      )}
      <details>
        <summary className="text-sm text-soft">More options</summary>
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <Field label="Name">
            {(p) => (
              <input
                {...p}
                className="input"
                placeholder="Chosen for you"
                maxLength={200}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            )}
          </Field>
          <Field label="Where to run">
            {(p) => (
              <select
                {...p}
                className="input"
                value={workerId}
                onChange={(e) => setWorkerId(e.target.value)}
              >
                <option value="">First free worker</option>
                {usable.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name}
                    {w.online ? '' : ' (offline)'}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Start from">
            {(p) => (
              <select
                {...p}
                className="input"
                value={baseId}
                onChange={(e) => setBaseId(e.target.value)}
              >
                <option value="">General knowledge (recommended)</option>
                {models.data?.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </select>
            )}
          </Field>
          {Object.entries(OPTIONS).map(([key, o]) => (
            <Field key={key} label={o.name}>
              {(p) => (
                <input
                  {...p}
                  type="number"
                  className="input"
                  placeholder="Chosen for you"
                  min={o.min}
                  max={o.max}
                  step={o.step}
                  value={options[key] ?? ''}
                  onChange={(e) => setOptions({ ...options, [key]: e.target.value })}
                />
              )}
            </Field>
          ))}
        </div>
      </details>
      <Problem error={start.error} />
      <Button type="submit" look="primary" busy={start.isPending}>
        Start training
      </Button>
    </form>
  );
}
