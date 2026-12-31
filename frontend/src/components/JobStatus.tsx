import type { Job } from '../lib/types';
import { post } from '../lib/api';
import { useAuth } from '../lib/auth';
import { isActive, useChange } from '../lib/queries';
import { Badge, Button, Problem, Progress } from './ui';

const LOOK = {
  queued: { name: 'Waiting', tone: 'plain' },
  running: { name: 'Running', tone: 'warn' },
  succeeded: { name: 'Finished', tone: 'good' },
  failed: { name: 'Failed', tone: 'bad' },
  cancelled: { name: 'Stopped', tone: 'plain' },
} as const;

export function JobStatus({ job }: { job: Job }) {
  const look = LOOK[job.status];
  return (
    <Badge tone={look.tone}>
      {job.cancel_requested && job.status === 'running' ? 'Stopping' : look.name}
    </Badge>
  );
}

/** How far a job is, with a way to stop it, or to try again if it did not work. */
export function JobProgress({
  job,
  what,
  refresh,
}: {
  job: Job;
  what: string;
  refresh: unknown[][];
}) {
  const { can } = useAuth();
  const active = isActive(job);
  const act = useChange(() => post(`/jobs/${job.id}/${active ? 'cancel' : 'retry'}`), refresh);
  if (job.status === 'succeeded') return null;
  return (
    <div className="space-y-2">
      {active ? (
        <>
          <Progress value={job.progress} label={what} />
          <p className="text-sm text-soft">{job.message || 'Waiting for a worker'}</p>
        </>
      ) : (
        <Problem error={new Error(job.error || 'This was stopped.')} />
      )}
      {can('developer') && !job.cancel_requested && (
        <Button look={active ? 'quiet' : 'plain'} busy={act.isPending} onClick={() => act.mutate()}>
          {active ? 'Stop' : 'Try again'}
        </Button>
      )}
      <Problem error={act.error} />
    </div>
  );
}
