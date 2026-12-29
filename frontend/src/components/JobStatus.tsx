import type { Job } from '../lib/types';
import { Badge } from './ui';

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
