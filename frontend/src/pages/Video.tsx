import { ArrowLeft, Trash2 } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router';
import { JobProgress, JobStatus } from '../components/JobStatus';
import { Badge, Button, Confirm, DownloadLink, Field, Loaded, Problem } from '../components/ui';
import { del, post } from '../lib/api';
import { useAuth } from '../lib/auth';
import { ago, clock, fromClock, plural } from '../lib/format';
import { useChange, useModels, useVideo } from '../lib/queries';
import type { Clip, VideoDetail, VideoRun } from '../lib/types';
import { useShared } from './ProjectLayout';

const MAX_FRAMES = 3000;
const RATES = [1, 2, 5, 10];

export function VideoPage() {
  const { videoId = '' } = useParams();
  const { project } = useShared();
  const { can } = useAuth();
  const video = useVideo(project.id, videoId);
  return (
    <div className="space-y-6">
      <Link to={`/projects/${project.id}/videos`} className="link flex items-center gap-1 text-sm">
        <ArrowLeft size={15} aria-hidden /> All videos
      </Link>
      <Loaded query={video}>
        {(v) => (
          <>
            <div>
              <h2 className="break-words">{v.filename}</h2>
              {v.info && (
                <p className="mt-1 text-sm text-soft">
                  {clock(v.info.duration)}, {v.info.width} × {v.info.height},{' '}
                  {Math.round(v.info.fps * 10) / 10} frames per second
                </p>
              )}
            </div>
            {v.info ? (
              <>
                <Pick video={v} info={v.info} editing={can('developer')} />
                <Sections video={v} />
                {project.task !== 'classify' && <Runs video={v} />}
              </>
            ) : (
              v.job && (
                <JobProgress
                  job={v.job}
                  what={`${v.filename} looked through`}
                  refresh={[['project', project.id, 'videos']]}
                />
              )
            )}
          </>
        )}
      </Loaded>
    </div>
  );
}

/** Look over the whole recording and choose a part of it. */
function Pick({
  video,
  info,
  editing,
}: {
  video: VideoDetail;
  info: NonNullable<VideoDetail['info']>;
  editing: boolean;
}) {
  const [at, setAt] = useState(0);
  const [start, setStart] = useState('0:00');
  const [end, setEnd] = useState(clock(Math.min(30, info.duration)));
  const [rate, setRate] = useState('5');
  const strip = useRef<HTMLDivElement>(null);
  const picture = Math.min(info.pictures - 1, Math.floor(at / info.interval));
  const url = (n: number) => `/api/videos/${video.id}/overview/${n}`;
  const cut = useChange(
    (body: { start: number; end: number; fps: number }) => post(`/videos/${video.id}/clips`, body),
    [['project', video.project_id, 'videos']],
  );

  useEffect(() => {
    const tile = strip.current?.children[picture] as HTMLElement | undefined;
    const row = strip.current;
    if (!tile || !row) return;
    row.scrollTo({ left: tile.offsetLeft - row.offsetLeft - row.clientWidth / 2 + 60 });
  }, [picture]);

  const [from, to] = [fromClock(start), fromClock(end)];
  const fps = rate === 'all' ? info.fps : Number(rate);
  const last = Math.min(to ?? 0, info.duration);
  const frames = from === null || to === null ? 0 : Math.floor((last - from) * fps);
  const wrong =
    from === null || to === null
      ? 'Write times like 1:30 or 1:02:30.'
      : from >= last
        ? 'The end must come after the start, and inside the video.'
        : frames < 2
          ? 'Choose a longer section.'
          : frames > MAX_FRAMES
            ? `That is ${plural(frames, 'frame')}. The most is ${MAX_FRAMES.toLocaleString()}, so choose a shorter section or fewer frames per second.`
            : '';

  return (
    <section aria-labelledby="pick" className="card space-y-4">
      <h2 id="pick">Find the part you need</h2>
      <div className="grid gap-5 lg:grid-cols-[1fr_20rem]">
        <img
          src={url(picture)}
          alt={`The video at ${clock(at)}`}
          className="mx-auto h-[36vh] w-full rounded bg-page object-contain"
        />
        {editing && (
          <form
            className="space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              if (!wrong) cut.mutate({ start: from!, end: last, fps });
            }}
          >
            {(
              [
                ['Start', start, setStart],
                ['End', end, setEnd],
              ] as const
            ).map(([name, value, set]) => (
              <div key={name} className="flex items-end gap-2">
                <div className="grow">
                  <Field label={name}>
                    {(p) => (
                      <input
                        {...p}
                        className="input"
                        value={value}
                        onChange={(e) => set(e.target.value)}
                      />
                    )}
                  </Field>
                </div>
                <Button className="whitespace-nowrap" onClick={() => set(clock(at))}>
                  {name} here
                </Button>
              </div>
            ))}
            <Field
              label="Frames per second"
              help="5 is enough for most tracking. More helps with fast objects."
            >
              {(p) => (
                <select
                  {...p}
                  className="input"
                  value={rate}
                  onChange={(e) => setRate(e.target.value)}
                >
                  {RATES.filter((r) => r < info.fps).map((r) => (
                    <option key={r}>{r}</option>
                  ))}
                  <option value="all">All ({Math.round(info.fps * 10) / 10})</option>
                </select>
              )}
            </Field>
            <p className={`text-sm ${wrong ? 'text-warn' : 'text-soft'}`} role="status">
              {wrong || `This makes ${plural(frames, 'frame')}.`}
            </p>
            <Problem error={cut.error} />
            <Button look="primary" type="submit" disabled={!!wrong} busy={cut.isPending}>
              Cut this section
            </Button>
          </form>
        )}
      </div>
      <label className="flex items-center gap-3 text-sm">
        <span className="w-28 shrink-0 tabular-nums">
          {clock(at)} / {clock(info.duration)}
        </span>
        <input
          type="range"
          aria-label="Position in the video"
          aria-valuetext={clock(at)}
          className="w-full accent-accent"
          min={0}
          max={info.duration}
          step={info.interval}
          value={at}
          onChange={(e) => setAt(Number(e.target.value))}
        />
      </label>
      {/* The slider does the same for keyboards and screen readers. */}
      <div ref={strip} aria-hidden className="flex gap-1 overflow-x-auto pb-2">
        {Array.from({ length: info.pictures }, (_, n) => {
          const time = n * info.interval;
          const inside = from !== null && time + info.interval > from && time < last;
          return (
            <button
              key={n}
              type="button"
              tabIndex={-1}
              onClick={() => setAt(time)}
              className={`w-28 shrink-0 border-b-4 text-xs text-soft ${inside ? 'border-accent' : 'border-transparent'} ${n === picture ? 'outline-2 -outline-offset-2 outline-ink' : ''}`}
            >
              <img
                src={url(n)}
                alt=""
                loading="lazy"
                className="aspect-video w-full bg-page object-contain"
              />
              {clock(time)}
            </button>
          );
        })}
      </div>
    </section>
  );
}

function Sections({ video }: { video: VideoDetail }) {
  const { can } = useAuth();
  const { project } = useShared();
  const [removing, setRemoving] = useState<Clip | null>(null);
  const remove = useChange(
    (c: Clip) => del(`/clips/${c.id}`),
    [['project', project.id]],
    () => setRemoving(null),
  );
  if (!video.clips.length) return null;
  const name = (c: Clip) => `${clock(c.start)} to ${clock(c.end)}`;
  return (
    <section aria-labelledby="sections" className="space-y-3">
      <h2 id="sections">Sections</h2>
      <ul className="space-y-2">
        {video.clips.map((c) => (
          <li key={c.id} className="card flex flex-wrap items-center gap-4 p-4">
            <div className="min-w-60 grow space-y-1.5">
              <p className="font-medium">{name(c)}</p>
              {c.frames ? (
                <p className="text-sm text-soft">
                  {plural(c.frames, 'frame')}
                  {project.task === 'detect' && `, ${plural(c.tracks, 'tracked object')}`}
                </p>
              ) : (
                c.job && (
                  <JobProgress
                    job={c.job}
                    what={`Section ${name(c)} cut`}
                    refresh={[['project', project.id, 'videos']]}
                  />
                )
              )}
            </div>
            {c.finished_revision !== null &&
              (c.finished_revision === c.revision ? (
                <Badge tone="good">Frames in use</Badge>
              ) : (
                <Badge tone="warn">Changed since its frames were used</Badge>
              ))}
            {c.frames > 0 && (
              <Link
                className="link text-sm"
                to={`/projects/${project.id}/videos/sections/${c.id}`}
                aria-label={`${project.task === 'detect' ? 'Track objects' : 'Open'}, ${name(c)}`}
              >
                {project.task === 'detect' ? 'Track objects' : 'Open'}
              </Link>
            )}
            {can('developer') && (
              <button
                type="button"
                className="p-1 text-soft hover:text-bad"
                aria-label={`Delete section ${name(c)}`}
                onClick={() => setRemoving(c)}
              >
                <Trash2 size={16} aria-hidden />
              </button>
            )}
          </li>
        ))}
      </ul>
      {removing && (
        <Confirm
          title={`Delete the section ${name(removing)}?`}
          action="Delete section"
          busy={remove.isPending}
          error={remove.error}
          onConfirm={() => remove.mutate(removing)}
          onClose={() => setRemoving(null)}
        >
          Its tracks are deleted too. Images you made from it stay.
        </Confirm>
      )}
    </section>
  );
}

function Runs({ video }: { video: VideoDetail }) {
  const { can } = useAuth();
  const models = useModels(video.project_id).data ?? [];
  const [picked, setPicked] = useState('');
  const [rate, setRate] = useState('5');
  const model = picked || models[0]?.id;
  const refresh = [['project', video.project_id, 'videos']];
  const start = useChange(
    () => post(`/videos/${video.id}/runs`, { model_id: model, fps: Number(rate) }),
    refresh,
  );
  return (
    <section aria-labelledby="runs" className="space-y-3">
      <h2 id="runs">Run a model on the whole video</h2>
      <p className="text-soft">
        Finds and counts objects from start to end. You get a video with the objects marked, and a
        table to open in a spreadsheet.
      </p>
      {!models.length && <p className="text-sm text-soft">Train a model first.</p>}
      {models.length > 0 && can('developer') && (
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Model">
            {(p) => (
              <select
                {...p}
                className="input"
                value={model}
                onChange={(e) => setPicked(e.target.value)}
              >
                {models.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Frames per second">
            {(p) => (
              <select
                {...p}
                className="input"
                value={rate}
                onChange={(e) => setRate(e.target.value)}
              >
                {RATES.map((r) => (
                  <option key={r}>{r}</option>
                ))}
              </select>
            )}
          </Field>
          <Button look="primary" busy={start.isPending} onClick={() => start.mutate()}>
            Run
          </Button>
        </div>
      )}
      <Problem error={start.error} />
      <ul className="space-y-4">
        {video.runs.map((r) => (
          <li key={r.id} className="card space-y-4">
            <Result run={r} projectId={video.project_id} />
          </li>
        ))}
      </ul>
    </section>
  );
}

function Result({ run, projectId }: { run: VideoRun; projectId: string }) {
  const { can } = useAuth();
  const player = useRef<HTMLVideoElement>(null);
  const [removing, setRemoving] = useState(false);
  const refresh = [['project', projectId, 'videos']];
  const remove = useChange(() => del(`/video-runs/${run.id}`), refresh);
  const { summary } = run;
  const names = Object.keys(summary?.objects ?? {}).sort(
    (a, b) => summary!.objects[b] - summary!.objects[a],
  );
  return (
    <>
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="font-medium">{run.model}</h3>
        <JobStatus job={run.job} />
        <span className="text-sm text-soft">{ago(run.created_at)}</span>
        {can('developer') && (
          <button
            type="button"
            className="ml-auto p-1 text-soft hover:text-bad"
            aria-label={`Delete the result of ${run.model}`}
            onClick={() => setRemoving(true)}
          >
            <Trash2 size={16} aria-hidden />
          </button>
        )}
      </div>
      {!summary && (
        <JobProgress job={run.job} what={`${run.model} on this video`} refresh={refresh} />
      )}
      {summary && (
        <div className="grid gap-5 lg:grid-cols-2">
          {/* eslint-disable-next-line jsx-a11y/media-has-caption -- it has no sound */}
          <video
            ref={player}
            controls
            preload="metadata"
            aria-label={`The video with what ${run.model} found`}
            src={`/api/video-runs/${run.id}/video`}
            className="max-h-[50vh] w-full rounded bg-page"
          />
          <div className="space-y-4">
            {names.length ? (
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">Class</th>
                    <th scope="col">Objects</th>
                    <th scope="col" className="w-full">
                      When
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {names.map((n) => (
                    <tr key={n}>
                      <td>{n}</td>
                      <td className="tabular-nums">{summary.objects[n].toLocaleString()}</td>
                      <td>
                        <When
                          name={n}
                          steps={summary.timeline[n] ?? []}
                          duration={summary.duration}
                          onPick={(t) => {
                            if (player.current) player.current.currentTime = t;
                          }}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p>The model found nothing in this video.</p>
            )}
            <p className="text-sm text-soft">
              Each object is counted once while it stays in view. One that leaves and comes back
              later counts again.
            </p>
            <div className="flex flex-wrap gap-2">
              <DownloadLink href={`/api/video-runs/${run.id}/video?download=true`}>
                Download video
              </DownloadLink>
              <DownloadLink href={`/api/video-runs/${run.id}/objects`}>Download table</DownloadLink>
            </div>
          </div>
        </div>
      )}
      {removing && (
        <Confirm
          title="Delete this result?"
          action="Delete result"
          busy={remove.isPending}
          error={remove.error}
          onConfirm={() => remove.mutate()}
          onClose={() => setRemoving(false)}
        >
          The marked video and the table are deleted. Your own video stays.
        </Confirm>
      )}
    </>
  );
}

/** How many objects of a class are in view over time. Clicking goes to that moment. */
function When({
  name,
  steps,
  duration,
  onPick,
}: {
  name: string;
  steps: number[];
  duration: number;
  onPick: (seconds: number) => void;
}) {
  const most = Math.max(1, ...steps);
  const time = (i: number) => (i / steps.length) * duration;
  const busiest = steps.indexOf(Math.max(...steps));
  return (
    <svg
      role="img"
      aria-label={`${name} over time. At most ${most} at once, at ${clock(time(busiest))}.`}
      viewBox={`0 0 ${Math.max(1, steps.length)} 20`}
      preserveAspectRatio="none"
      className="h-8 w-full min-w-40"
    >
      <rect width={steps.length} height={20} className="fill-page" />
      {steps.map((v, i) => (
        <g key={i} className="cursor-pointer" onClick={() => onPick(time(i))}>
          <title>{`${clock(time(i))}: ${v} at once`}</title>
          <rect x={i} width={1} height={20} fill="transparent" />
          <rect
            x={i}
            y={20 - (v / most) * 19}
            width={0.85}
            height={(v / most) * 19}
            className="fill-series"
          />
        </g>
      ))}
    </svg>
  );
}
