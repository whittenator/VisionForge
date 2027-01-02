import { Plus } from 'lucide-react';
import { useState } from 'react';
import {
  Badge,
  Button,
  Choices,
  Confirm,
  CopyBox,
  Dialog,
  Field,
  Loaded,
  Problem,
} from '../components/ui';
import { del, patch, post } from '../lib/api';
import { useAuth } from '../lib/auth';
import { ago, bytes, percent, plural } from '../lib/format';
import { useChange, useWorkers } from '../lib/queries';
import type { Worker } from '../lib/types';

type Gpu = 'cuda' | 'rocm' | 'cpu';
const GPUS: { value: Gpu; name: string; help: string }[] = [
  { value: 'cuda', name: 'NVIDIA', help: 'Needs the NVIDIA driver and Container Toolkit.' },
  { value: 'rocm', name: 'AMD', help: 'Needs a GPU and driver supported by ROCm.' },
  { value: 'cpu', name: 'No GPU', help: 'Fine for predictions. Slow for training.' },
];

export function Workers() {
  const { can } = useAuth();
  const [adding, setAdding] = useState(false);
  const workers = useWorkers();
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1>Workers</h1>
          <p className="mt-1 text-soft">The machines that train and run your models.</p>
        </div>
        {can('admin') && (
          <Button look="primary" onClick={() => setAdding(true)}>
            <Plus size={16} aria-hidden /> Add worker
          </Button>
        )}
      </div>
      <Loaded query={workers}>
        {(rows) => (
          <ul className="grid gap-4 lg:grid-cols-2">
            {rows.map((w) => (
              <WorkerCard key={w.id} worker={w} />
            ))}
          </ul>
        )}
      </Loaded>
      {adding && <AddWorker onClose={() => setAdding(false)} />}
    </div>
  );
}

function Meter({ label, value, text }: { label: string; value: number; text: string }) {
  return (
    <div>
      <div className="mb-1 flex justify-between gap-2 text-sm">
        <span className="truncate text-soft">{label}</span>
        <span className="whitespace-nowrap tabular-nums">{text}</span>
      </div>
      <div className="h-1.5 rounded-full bg-raised">
        <div
          className="h-full rounded-full bg-series"
          style={{ width: percent(Math.min(1, value)) }}
        />
      </div>
    </div>
  );
}

function WorkerCard({ worker: w }: { worker: Worker }) {
  const { can } = useAuth();
  const [dialog, setDialog] = useState<'token' | 'remove' | null>(null);
  const { hardware: h, telemetry: t } = w;
  const refresh = [['workers'], ['system']];
  const change = useChange(
    (body: { enabled: boolean }) => patch(`/workers/${w.id}`, body),
    refresh,
  );
  const remove = useChange(
    () => del(`/workers/${w.id}`),
    refresh,
    () => setDialog(null),
  );
  return (
    <li className="card space-y-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2>{w.name}</h2>
          <p className="mt-0.5 text-sm text-soft">
            {w.online
              ? w.jobs.length
                ? w.jobs.join(', ')
                : 'Ready for work'
              : `Last seen ${ago(w.last_seen_at)}`}
          </p>
        </div>
        <Badge tone={!w.enabled ? 'plain' : w.online ? 'good' : 'bad'}>
          {!w.enabled ? 'Switched off' : w.online ? 'Online' : 'Offline'}
        </Badge>
      </div>
      {!!h.gpus?.length && !h.gpu_ready && (
        <p className="text-sm text-warn">
          The GPU was found but cannot be used. Check the driver, and that you chose the right kind
          of GPU when adding this worker.
        </p>
      )}
      {w.online && h.memory && (
        <div className="space-y-3">
          {h.gpus?.map((g, i) => {
            const used = t.gpus?.[i]?.memory_used;
            // In WSL, nothing says how much is in use.
            return used === undefined ? (
              <p key={i} className="text-sm">
                {g.name}
                {g.memory > 0 && `, ${bytes(g.memory)}`}
              </p>
            ) : (
              <Meter
                key={i}
                label={g.name}
                value={used / g.memory}
                text={`${bytes(used)} of ${bytes(g.memory)}`}
              />
            );
          })}
          <Meter
            label={`Processor, ${plural(h.cores ?? 1, 'core')}`}
            value={(t.cpu ?? 0) / 100}
            text={percent((t.cpu ?? 0) / 100)}
          />
          <Meter
            label="Memory"
            value={(t.memory_used ?? 0) / h.memory}
            text={`${bytes(t.memory_used ?? 0)} of ${bytes(h.memory)}`}
          />
          <Meter label="Disk" value={t.disk_used ?? 0} text={percent(t.disk_used ?? 0)} />
        </div>
      )}
      <Problem error={change.error} />
      {can('admin') && (
        <div className="flex flex-wrap gap-2">
          <Button busy={change.isPending} onClick={() => change.mutate({ enabled: !w.enabled })}>
            {w.enabled ? 'Switch off' : 'Switch on'}
          </Button>
          {!w.is_local && (
            <>
              <Button onClick={() => setDialog('token')}>New install command</Button>
              <Button look="quiet" onClick={() => setDialog('remove')}>
                Remove
              </Button>
            </>
          )}
        </div>
      )}
      {dialog === 'token' && <NewToken worker={w} onClose={() => setDialog(null)} />}
      {dialog === 'remove' && (
        <Confirm
          title={`Remove ${w.name}?`}
          action="Remove"
          busy={remove.isPending}
          error={remove.error}
          onConfirm={() => remove.mutate()}
          onClose={() => setDialog(null)}
        >
          It loses access at once. Anything it is working on moves to another worker. To clean up
          the machine itself, run <code>docker rm -f visionforge-worker</code> on it.
        </Confirm>
      )}
    </li>
  );
}

function Command({ command, worker }: { command: string; worker?: Worker }) {
  return (
    <div className="space-y-4">
      <p>Run this on the machine. It needs Docker, and only connects outwards.</p>
      <CopyBox label="Install command" text={command} />
      <p className="text-sm text-soft">
        The command contains a secret and is shown only once. You can get a new one at any time.
      </p>
      <p role="status" className="flex items-center gap-2 text-sm">
        {worker?.online ? (
          <Badge tone="good">Connected</Badge>
        ) : (
          <Badge tone="warn">Waiting for it to connect</Badge>
        )}
      </p>
    </div>
  );
}

function AddWorker({ onClose }: { onClose: () => void }) {
  const [name, setName] = useState('');
  const [gpu, setGpu] = useState<Gpu>('cuda');
  const workers = useWorkers();
  const add = useChange(
    () => post<Worker & { command: string }>('/workers', { name, gpu }),
    [['workers']],
  );
  return (
    <Dialog title="Add worker" onClose={onClose}>
      {add.data ? (
        <div className="space-y-5">
          <Command
            command={add.data.command}
            worker={workers.data?.find((w) => w.id === add.data.id)}
          />
          <div className="flex justify-end">
            <Button onClick={onClose}>Done</Button>
          </div>
        </div>
      ) : (
        <form
          className="space-y-5"
          onSubmit={(e) => {
            e.preventDefault();
            add.mutate();
          }}
        >
          <Field label="Name" help="So you can tell your machines apart.">
            {(p) => (
              <input
                {...p}
                className="input"
                required
                maxLength={100}
                placeholder="gpu-box"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            )}
          </Field>
          <Choices label="GPU" value={gpu} onChange={setGpu} options={GPUS} />
          <Problem error={add.error} />
          <div className="flex justify-end gap-2">
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" look="primary" busy={add.isPending}>
              Continue
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

function NewToken({ worker, onClose }: { worker: Worker; onClose: () => void }) {
  const [gpu, setGpu] = useState<Gpu>('cuda');
  const create = useChange(
    () => post<{ command: string }>(`/workers/${worker.id}/new-token?gpu=${gpu}`),
    [['workers']],
  );
  return (
    <Dialog title={`New install command for ${worker.name}`} onClose={onClose}>
      {create.data ? (
        <Command command={create.data.command} worker={worker} />
      ) : (
        <div className="space-y-5">
          <p>The old command stops working, and the worker is offline until you run the new one.</p>
          <Choices label="GPU" value={gpu} onChange={setGpu} options={GPUS} />
          <Problem error={create.error} />
          <Button look="primary" busy={create.isPending} onClick={() => create.mutate()}>
            Create command
          </Button>
        </div>
      )}
    </Dialog>
  );
}
