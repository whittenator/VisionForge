import { useQueryClient } from '@tanstack/react-query';
import { Film, Trash2 } from 'lucide-react';
import { useRef, useState } from 'react';
import { Link } from 'react-router';
import { JobStatus } from '../components/JobStatus';
import { Button, Confirm, Empty, Loaded, Problem, Progress } from '../components/ui';
import { del } from '../lib/api';
import { useAuth } from '../lib/auth';
import { ago, bytes, clock, percent, plural } from '../lib/format';
import { isActive, useChange, useVideos } from '../lib/queries';
import type { Video } from '../lib/types';
import { dismiss, sendVideo, useUploads } from '../lib/uploads';
import { useShared } from './ProjectLayout';

export function Videos() {
  const { project } = useShared();
  const { can } = useAuth();
  const videos = useVideos(project.id);
  const uploads = useUploads(project.id);
  const client = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [removing, setRemoving] = useState<Video | null>(null);
  const refresh = [['project', project.id]];
  const remove = useChange(
    (v: Video) => del(`/videos/${v.id}`),
    refresh,
    () => setRemoving(null),
  );

  const add = (list: FileList | null) => {
    for (const file of list ?? []) {
      void sendVideo(project.id, file, () => {
        void client.invalidateQueries({ queryKey: ['project', project.id] });
      });
    }
  };
  const button = can('developer') && (
    <>
      <input
        ref={input}
        type="file"
        multiple
        accept="video/*,.mkv,.avi,.ts,.mts,.m2ts,.wmv,.flv"
        aria-label="Choose videos"
        className="sr-only"
        tabIndex={-1}
        onChange={(e) => {
          add(e.target.files);
          e.target.value = '';
        }}
      />
      <Button look="primary" onClick={() => input.current?.click()}>
        <Film size={16} aria-hidden /> Add videos
      </Button>
    </>
  );
  const problems = uploads.filter((u) => u.error);

  return (
    <Loaded query={videos}>
      {(list) => (
        <div className="space-y-5">
          {problems.map((u) => (
            <div key={u.name} className="flex items-center gap-3">
              <div className="grow">
                <Problem error={new Error(`${u.name}: ${u.error}`)} />
              </div>
              <Button onClick={() => dismiss(u)}>Dismiss</Button>
            </div>
          ))}
          {list.length === 0 ? (
            <Empty title="No videos yet">
              <p>
                Add a recording to track objects and train on its frames, or to run a finished model
                on it. Recordings of several hours are fine.
              </p>
              {button}
            </Empty>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-4">
                <p className="text-soft">{plural(list.length, 'video')}</p>
                {button}
              </div>
              <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {list.map((v) => (
                  <li key={v.id} className="card flex flex-col gap-3 p-3">
                    <Card
                      video={v}
                      sending={uploads.some((u) => u.video === v.id && !u.error)}
                      link={`/projects/${project.id}/videos/${v.id}`}
                    />
                    {can('developer') && (
                      <button
                        type="button"
                        className="mt-auto flex items-center gap-1.5 self-end p-1 text-sm text-soft hover:text-bad"
                        aria-label={`Delete ${v.filename}`}
                        onClick={() => setRemoving(v)}
                      >
                        <Trash2 size={15} aria-hidden /> Delete
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </>
          )}
          {removing && (
            <Confirm
              title={`Delete ${removing.filename}?`}
              action="Delete video"
              busy={remove.isPending}
              error={remove.error}
              onConfirm={() => remove.mutate(removing)}
              onClose={() => setRemoving(null)}
            >
              This also deletes its sections, tracks and results. Images you made from it stay.
            </Confirm>
          )}
        </div>
      )}
    </Loaded>
  );
}

function Card({ video: v, sending, link }: { video: Video; sending: boolean; link: string }) {
  const name = (
    <h2 className="truncate text-base" title={v.filename}>
      {v.filename}
    </h2>
  );
  if (v.received < v.parts) {
    const done = v.received / v.parts;
    return (
      <>
        {name}
        <Progress value={done} label={`${v.filename} uploaded`} />
        <p className="text-sm text-soft">
          {sending
            ? `Uploading, ${percent(done)} of ${bytes(v.size_bytes)}. You can work elsewhere in VisionForge, but keep it open.`
            : `The upload stopped at ${percent(done)}. Choose the same file again to continue.`}
        </p>
      </>
    );
  }
  if (!v.info) {
    return (
      <>
        {name}
        {v.job && isActive(v.job) && (
          <Progress value={v.job.progress} label={`${v.filename} looked through`} />
        )}
        <p className="text-sm text-soft">
          {v.job && isActive(v.job)
            ? v.job.message || 'Waiting for a worker to look through it'
            : v.job?.error || 'This video could not be read.'}
        </p>
        {v.job && !isActive(v.job) && (
          <div>
            <JobStatus job={v.job} />
          </div>
        )}
      </>
    );
  }
  return (
    <Link to={link} className="space-y-3 rounded hover:text-accent">
      <img
        src={`/api/videos/${v.id}/overview/${Math.floor(v.info.pictures / 2)}`}
        alt=""
        loading="lazy"
        className="aspect-video w-full rounded bg-page object-contain"
      />
      {name}
      <p className="text-sm text-soft">
        {clock(v.info.duration)}, {bytes(v.size_bytes)}, added {ago(v.created_at)}
        {!!v.sections && `, ${plural(v.sections, 'section')}`}
      </p>
    </Link>
  );
}
