import { useQuery } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router';
import { JobStatus } from '../components/JobStatus';
import { LineChart } from '../components/LineChart';
import { Button, Confirm, LinkButton, Loaded, Problem, Progress } from '../components/ui';
import { del, get, post } from '../lib/api';
import { useAuth } from '../lib/auth';
import { duration, percent, plural, SIZES } from '../lib/format';
import { isActive, useChange } from '../lib/queries';
import type { HistoryRow, Run } from '../lib/types';

export function RunPage() {
  const { runId = '' } = useParams();
  const { can } = useAuth();
  const navigate = useNavigate();
  const [deleting, setDeleting] = useState(false);
  const query = useQuery({
    queryKey: ['run', runId],
    queryFn: () => get<Run>(`/runs/${runId}`),
    refetchInterval: (q) => (isActive(q.state.data?.job) ? 2000 : false),
  });
  const projectId = query.data?.project_id ?? '';
  const refresh = [
    ['run', runId],
    ['project', projectId],
  ];
  const stop = useChange(() => post(`/jobs/${query.data?.job.id}/cancel`), refresh);
  const retry = useChange(() => post(`/jobs/${query.data?.job.id}/retry`), refresh);
  const remove = useChange(
    () => del(`/runs/${runId}`),
    [['project', projectId]],
    () => void navigate(`/projects/${projectId}/train`),
  );
  return (
    <Loaded query={query}>
      {(run) => {
        const { job } = run;
        const active = isActive(job);
        const series = (key: keyof HistoryRow) =>
          run.history.flatMap((h) => (h[key] === undefined ? [] : [{ x: h.epoch, y: h[key] }]));
        return (
          <div className="space-y-6">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <h2 className="flex items-center gap-3">
                  {run.name} <JobStatus job={job} />
                </h2>
                <p className="mt-1 text-sm text-soft">
                  {[
                    SIZES[run.config.size]?.name,
                    `version ${run.snapshot.number} with ${plural(run.snapshot.counts.images, 'image')}`,
                    run.worker && `on ${run.worker}`,
                    job.started_at && duration(job.started_at, job.finished_at),
                  ]
                    .filter(Boolean)
                    .join(', ')}
                </p>
              </div>
              <div className="flex gap-2">
                {run.model_id && (
                  <LinkButton look="primary" to={`/projects/${projectId}/results/${run.model_id}`}>
                    See results
                  </LinkButton>
                )}
                {can('developer') && active && (
                  <Button
                    busy={stop.isPending || job.cancel_requested}
                    onClick={() => stop.mutate()}
                  >
                    {job.cancel_requested ? 'Stopping' : 'Stop'}
                  </Button>
                )}
                {can('developer') && ['failed', 'cancelled'].includes(job.status) && (
                  <Button look="primary" busy={retry.isPending} onClick={() => retry.mutate()}>
                    Try again
                  </Button>
                )}
                {can('developer') && !active && (
                  <Button onClick={() => setDeleting(true)}>Delete</Button>
                )}
              </div>
            </div>
            <Problem error={stop.error ?? retry.error} />
            {job.status === 'failed' && <Problem error={new Error(job.error || 'It failed.')} />}
            {active && (
              <div className="card space-y-2">
                <Progress value={job.progress} label="Training progress" />
                <p className="text-sm text-soft" role="status">
                  {job.status === 'queued'
                    ? 'Waiting for a free worker. You can leave this page.'
                    : `${percent(job.progress)}. ${job.message || 'Starting'}`}
                </p>
              </div>
            )}
            <div className="grid gap-4 lg:grid-cols-2">
              <LineChart
                title="Score on images kept aside for checking (higher is better)"
                data={series('score')}
                format={percent}
              />
              <LineChart
                title="Training error (lower is better)"
                data={series('loss')}
                format={(v) => v.toFixed(2)}
              />
            </div>
            <Log jobId={job.id} active={active} />
            {deleting && (
              <Confirm
                title={`Delete the run ${run.name}?`}
                action="Delete"
                busy={remove.isPending}
                error={remove.error}
                onConfirm={() => remove.mutate()}
                onClose={() => setDeleting(false)}
              >
                The log and charts are removed. If the run made a model, the model stays.
              </Confirm>
            )}
          </div>
        );
      }}
    </Loaded>
  );
}

interface Line {
  id: number;
  line: string;
}

function Log({ jobId, active }: { jobId: string; active: boolean }) {
  const [open, setOpen] = useState(false);
  const [lines, setLines] = useState<Line[]>([]);
  const [error, setError] = useState<Error | null>(null);
  const box = useRef<HTMLPreElement>(null);
  const last = lines.at(-1)?.id ?? 0;
  useEffect(() => {
    if (!open) return;
    let ended = false;
    const load = async () => {
      try {
        const more = await get<Line[]>(`/jobs/${jobId}/logs?after=${last}`);
        if (ended) return;
        setError(null);
        if (more.length) setLines((old) => [...old, ...more].slice(-5000));
        else if (active) timer = setTimeout(() => void load(), 2000);
      } catch (e) {
        if (!ended) setError(e as Error);
      }
    };
    let timer = setTimeout(() => void load(), 0);
    return () => {
      ended = true;
      clearTimeout(timer);
    };
  }, [open, jobId, last, active]);
  useEffect(() => {
    const element = box.current;
    if (!element) return;
    const near = element.scrollHeight - element.scrollTop - element.clientHeight < 200;
    if (near) element.scrollTop = element.scrollHeight;
  }, [lines]);
  return (
    <details onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="text-sm text-soft">Technical log</summary>
      <Problem error={error} />
      <pre
        ref={box}
        // Scrollable, so it must be reachable with the keyboard.
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        className="mt-3 max-h-96 overflow-auto rounded-md border border-line bg-black/40 p-4 text-xs whitespace-pre-wrap"
      >
        {lines.map((l) => l.line).join('\n') || 'Nothing yet.'}
      </pre>
    </details>
  );
}
