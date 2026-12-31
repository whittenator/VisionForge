import { useQueryClient } from '@tanstack/react-query';
import { Upload } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { ApiError, upload } from '../lib/api';
import { plural } from '../lib/format';
import { isActive, useJob } from '../lib/queries';
import { isVideo, sendVideo } from '../lib/uploads';
import type { Job, Project } from '../lib/types';
import { Button, Dialog, Problem, Progress } from './ui';

const PARALLEL = 4;
const FORMATS: Record<Project['task'], string> = {
  detect: 'COCO or YOLO labels',
  segment: 'COCO or YOLO outlines',
  classify: 'one folder per class',
};

interface Tally {
  total: number;
  added: number;
  duplicates: number;
  problems: string[];
}

/** One place to add images: loose files, or a zip with or without labels. */
export function AddData({ project, onClose }: { project: Project; onClose: () => void }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const input = useRef<HTMLInputElement>(null);
  const stopped = useRef(false);
  const [over, setOver] = useState(false);
  const [tally, setTally] = useState<Tally | null>(null);
  const [sending, setSending] = useState<number | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const job = useJob(jobId).data;
  const finished = tally ? tally.added + tally.duplicates + tally.problems.length : 0;
  const busy =
    (!!tally && finished < tally.total) || sending !== null || (!!jobId && isActive(job));

  const refresh = () => {
    void client.invalidateQueries({ queryKey: ['project', project.id] });
    void client.invalidateQueries({ queryKey: ['projects'] });
  };
  useEffect(() => {
    if (job && !isActive(job)) refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job?.status]);
  useEffect(() => {
    stopped.current = false;
    return () => {
      stopped.current = true;
    };
  }, []);

  const start = async (list: FileList | null) => {
    const chosen = [...(list ?? [])];
    if (!chosen.length || busy) return;
    const videos = chosen.filter(isVideo);
    for (const file of videos) void sendVideo(project.id, file, refresh);
    const files = chosen.filter((f) => !isVideo(f));
    if (!files.length) {
      onClose();
      void navigate(`/projects/${project.id}/videos`);
      return;
    }
    setError(null);
    setJobId(null);
    setTally(null);
    const archives = files.filter((f) => /\.zip$/i.test(f.name));
    if (archives.length) {
      if (files.length > 1) {
        setError(new Error('Add one zip file at a time, without other files.'));
        return;
      }
      setSending(0);
      try {
        const created = await upload<Job>(
          `/projects/${project.id}/import`,
          archives[0],
          setSending,
        );
        setJobId(created.id);
      } catch (e) {
        setError(e as Error);
      } finally {
        setSending(null);
      }
      return;
    }
    const now: Tally = { total: files.length, added: 0, duplicates: 0, problems: [] };
    setTally({ ...now });
    const queue = [...files];
    const lane = async () => {
      for (let file = queue.shift(); file && !stopped.current; file = queue.shift()) {
        try {
          await upload(`/projects/${project.id}/images`, file);
          now.added += 1;
        } catch (e) {
          if (e instanceof ApiError && e.status === 409) now.duplicates += 1;
          else now.problems.push(`${file.name}: ${(e as Error).message}`);
        }
        setTally({ ...now, problems: [...now.problems] });
      }
    };
    await Promise.all(Array.from({ length: PARALLEL }, lane));
    refresh();
  };

  const result = job?.result as {
    images_added: number;
    images_labeled: number;
    duplicates_skipped: number;
    warnings: string[];
  } | null;
  const problems = [...(tally?.problems ?? []), ...(result?.warnings ?? [])];

  return (
    <Dialog title="Add images" onClose={onClose}>
      <div className="space-y-5">
        <div
          role="presentation"
          onDragOver={(e) => {
            e.preventDefault();
            setOver(true);
          }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setOver(false);
            void start(e.dataTransfer.files);
          }}
          className={`rounded-lg border-2 border-dashed px-6 py-10 text-center ${over ? 'border-accent bg-accent/5' : 'border-line'}`}
        >
          <Upload className="mx-auto mb-3 text-soft" aria-hidden />
          <p className="mb-4">Drop images, videos or a zip file here</p>
          <input
            ref={input}
            type="file"
            multiple
            accept="image/*,video/*,.zip"
            aria-label="Choose files"
            className="sr-only"
            tabIndex={-1}
            onChange={(e) => {
              void start(e.target.files).then(() => (e.target.value = ''));
            }}
          />
          <Button look="primary" disabled={busy} onClick={() => input.current?.click()}>
            Choose files
          </Button>
        </div>
        <p className="text-sm text-soft">
          A zip can hold just images, or images with labels ({FORMATS[project.task]}). Images that
          are already in this project are skipped. Videos appear under Videos.
        </p>
        {tally && (
          <div className="space-y-2">
            <Progress value={finished / tally.total} label="Images uploaded" />
            <p role="status" className="text-sm">
              {busy
                ? `Uploading ${finished} of ${tally.total}. Keep this window open.`
                : `Added ${plural(tally.added, 'image')}.`}
              {tally.duplicates > 0 && ` Skipped ${plural(tally.duplicates, 'duplicate')}.`}
            </p>
          </div>
        )}
        {sending !== null && (
          <div className="space-y-2">
            <Progress value={sending} label="Archive uploaded" />
            <p className="text-sm">Uploading the archive. Keep this window open.</p>
          </div>
        )}
        {job && isActive(job) && (
          <div className="space-y-2">
            <Progress value={job.progress} label="Images imported" />
            <p role="status" className="text-sm">
              {job.message || 'Reading the archive'}. You can close this window.
            </p>
          </div>
        )}
        {result && (
          <p role="status" className="text-sm">
            Added {plural(result.images_added, 'image')}, {result.images_labeled} with finished
            labels.
            {result.duplicates_skipped > 0 &&
              ` Skipped ${plural(result.duplicates_skipped, 'duplicate')}.`}
          </p>
        )}
        <Problem error={error ?? (job?.status === 'failed' ? new Error(job.error) : null)} />
        {problems.length > 0 && (
          <div className="rounded-md border border-warn/50 p-3 text-sm">
            <p className="font-medium text-warn">Not everything could be used</p>
            <ul className="mt-2 max-h-40 list-disc space-y-1 overflow-y-auto pl-5">
              {problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          </div>
        )}
        <div className="flex justify-end">
          <Button onClick={onClose}>{busy && tally ? 'Stop and close' : 'Close'}</Button>
        </div>
      </div>
    </Dialog>
  );
}
