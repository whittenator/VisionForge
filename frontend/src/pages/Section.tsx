import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ChevronLeft,
  ChevronRight,
  Hand,
  Keyboard,
  Maximize,
  Minus,
  MousePointer2,
  Pause,
  Play,
  Plus,
  Redo2,
  Sparkles,
  Square,
  Trash2,
  Undo2,
} from 'lucide-react';
import { useEffect, useMemo, useReducer, useRef, useState } from 'react';
import { Link, useParams } from 'react-router';
import { Canvas, type CanvasHandle, type Tool } from '../components/Canvas';
import { Button, Dialog, Field, Icon, Loaded, Problem, Progress } from '../components/ui';
import { frameUrl, get, post, put } from '../lib/api';
import { useAuth } from '../lib/auth';
import { clock, plural } from '../lib/format';
import { isActive, useJob, useProject } from '../lib/queries';
import { useSaving } from '../lib/saving';
import { boxAt, startTracks, tracksEditor, visible } from '../lib/tracks';
import type { Box, ClipDetail, Job, Label, LabelClass, ProjectDetail, Track } from '../lib/types';
import { rememberedClass } from './Label';

const AHEAD = 12;
const SHORTCUTS: [string, string][] = [
  ['Left / Right', 'One frame back or forward. With Shift, ten frames'],
  [', and .', 'Previous and next correction of the selected object'],
  ['P', 'Play and pause'],
  ['B / V', 'Draw a new object / select and move'],
  ['1 to 9', 'Choose a class, or change the selected object'],
  ['E', 'The selected object is gone from this frame on'],
  ['Backspace', 'Delete the selected object from all frames'],
  ['Ctrl+Z / Ctrl+Shift+Z', 'Undo and redo'],
  ['Space and drag', 'Move around'],
  ['Mouse wheel, + and -', 'Zoom'],
  ['0', 'Show the whole picture'],
];

export function SectionPage() {
  const { projectId = '', clipId = '' } = useParams();
  const project = useProject(projectId);
  const clip = useQuery({
    queryKey: ['clip', clipId],
    queryFn: () => get<ClipDetail>(`/clips/${clipId}`),
    staleTime: Infinity, // reloading would overwrite what is being drawn
    gcTime: 0,
  });
  return (
    <div className="flex h-full flex-col">
      <Loaded query={project}>
        {(p) => (
          <Loaded query={clip}>
            {(c) => (
              <Editor
                key={`${c.id}-${c.revision}`}
                project={p}
                clip={c}
                reload={() => void clip.refetch()}
              />
            )}
          </Loaded>
        )}
      </Loaded>
    </div>
  );
}

/** Loads frames before they are needed. Returns the last wanted frame that is ready to show. */
function useFrame(clip: ClipDetail, wanted: number): [number, boolean] {
  const [ready, setReady] = useState(0);
  const [failed, setFailed] = useState(false);
  const cache = useRef(new Map<number, HTMLImageElement>());
  useEffect(() => {
    const pictures = cache.current;
    const load = (n: number) => {
      let picture = pictures.get(n);
      if (!picture) {
        picture = new Image();
        picture.src = frameUrl(clip.id, n);
        pictures.set(n, picture);
      }
      return picture;
    };
    let current = true;
    load(wanted)
      .decode()
      .then(
        () => {
          if (!current) return;
          setReady(wanted);
          setFailed(false);
        },
        () => {
          pictures.delete(wanted); // so that going back to it tries again
          if (current) setFailed(true);
        },
      );
    for (let n = wanted + 1; n <= Math.min(wanted + AHEAD, clip.frames - 1); n += 1) load(n);
    for (const n of pictures.keys()) if (Math.abs(n - wanted) > 3 * AHEAD) pictures.delete(n);
    return () => {
      current = false;
    };
  }, [clip.id, clip.frames, wanted]);
  return [ready, failed];
}

function Editor({
  project,
  clip,
  reload,
}: {
  project: ProjectDetail;
  clip: ClipDetail;
  reload: () => void;
}) {
  const { can } = useAuth();
  const tracking = project.task === 'detect';
  const readOnly = !can('annotator') || !tracking;
  const [state, dispatch] = useReducer(tracksEditor, clip.tracks, startTracks);
  const [tool, setTool] = useState<Tool>(readOnly || clip.tracks.length ? 'select' : 'box');
  const [space, setSpace] = useState(false);
  const [classId, setClassId] = useState(() => rememberedClass(project));
  const [help, setHelp] = useState(false);
  const [notice, setNotice] = useState('');
  const [wanted, setWanted] = useState(0);
  const [playing, setPlaying] = useState(false);
  const canvas = useRef<CanvasHandle>(null);
  const classes = useMemo(() => new Map(project.classes.map((c) => [c.id, c])), [project.classes]);
  const [frame, failed] = useFrame(clip, wanted);

  const saving = useSaving({
    revision: clip.revision,
    value: state.tracks,
    version: state.version,
    readOnly,
    send: (tracks, revision) =>
      put<{ revision: number }>(`/clips/${clip.id}/tracks`, { tracks, revision }),
  });

  const last = clip.frames - 1;
  const go = (to: number) => setWanted(Math.min(Math.max(to, 0), last));
  const step = (by: number) => {
    setPlaying(false);
    go(wanted + by);
  };
  // Playing waits for each picture, so a slow connection means slower, not skipped frames.
  useEffect(() => {
    if (!playing || frame !== wanted) return;
    const timer = setTimeout(
      () => {
        if (wanted >= last) setPlaying(false);
        else setWanted(wanted + 1);
      },
      1000 / Math.min(clip.fps, 30),
    );
    return () => clearTimeout(timer);
  }, [playing, frame, wanted, last, clip.fps]);

  const here = state.tracks.flatMap((track) => {
    const box = boxAt(track, frame);
    return box ? [{ track, box }] : [];
  });
  const labels = here.map(({ track, box }): Label => ({
    type: 'box',
    geometry: box,
    class_id: track.class_id,
    source: 'manual',
  }));
  const chosen = state.tracks.find((t) => t.number === state.selected);
  const chosenIndex = here.findIndex((h) => h.track === chosen);

  const add = (box: Box) => {
    if (!classId) {
      setNotice('Add a class first, so you can say what this is.');
      return;
    }
    setNotice('');
    dispatch({ type: 'add', class_id: classId, frame, box });
    setTool('select'); // what follows is usually to go on and move this box
  };
  const pickClass = (c: LabelClass) => {
    setClassId(c.id);
    sessionStorage.setItem(`class-${project.id}`, c.id);
    if (!readOnly && chosen) dispatch({ type: 'class', number: chosen.number, class_id: c.id });
  };
  const select = (track: Track) => {
    setTool('select');
    dispatch({ type: 'select', number: track.number });
    if (!boxAt(track, frame)) {
      setPlaying(false);
      go(track.keyframes[0].frame);
    }
  };
  const jump = (forward: boolean) => {
    const frames = chosen?.keyframes.map((k) => k.frame) ?? [];
    const to = forward ? frames.find((f) => f > frame) : frames.findLast((f) => f < frame);
    if (to !== undefined) {
      setPlaying(false);
      go(to);
    }
  };

  const keys = (e: KeyboardEvent) => {
    const target = e.target as HTMLElement;
    if (help || target.closest('input:not([type=range]), textarea, select, dialog')) return;
    if (e.key === ' ') {
      if (target.closest('button, a')) return;
      e.preventDefault();
      setSpace(true);
      return;
    }
    const key = e.key.toLowerCase();
    if (e.altKey) return;
    const act = (action: () => void) => {
      e.preventDefault();
      action();
    };
    if (e.ctrlKey || e.metaKey) {
      if (readOnly) return;
      if (key === 'z') act(() => dispatch({ type: e.shiftKey ? 'redo' : 'undo' }));
      else if (key === 'y') act(() => dispatch({ type: 'redo' }));
      return;
    }
    if (key === 'arrowright') return act(() => step(e.shiftKey ? 10 : 1));
    if (key === 'arrowleft') return act(() => step(e.shiftKey ? -10 : -1));
    if (key === 'p') return act(() => setPlaying(!playing));
    if (key === ',' || key === '.') return act(() => jump(key === '.'));
    if (key === '+' || key === '=') return act(() => canvas.current?.zoom(1.25));
    if (key === '-') return act(() => canvas.current?.zoom(0.8));
    if (key === '0') return act(() => canvas.current?.fit());
    if (key === '?') return act(() => setHelp(true));
    if (key === 'escape') return dispatch({ type: 'select', number: null });
    if (readOnly) return;
    if (/^[1-9]$/.test(key)) {
      const c = project.classes[Number(key) - 1];
      if (c) act(() => pickClass(c));
    } else if (key === 'v') setTool('select');
    else if (key === 'b') setTool('box');
    else if (chosen && key === 'e') dispatch({ type: 'end', number: chosen.number, frame });
    else if (chosen && (key === 'backspace' || key === 'delete')) {
      act(() => dispatch({ type: 'remove', number: chosen.number }));
    }
  };
  const latestKeys = useRef(keys);
  useEffect(() => {
    latestKeys.current = keys;
  });
  useEffect(() => {
    const press = (e: KeyboardEvent) => latestKeys.current(e);
    const release = (e: KeyboardEvent) => e.key === ' ' && setSpace(false);
    window.addEventListener('keydown', press);
    window.addEventListener('keyup', release);
    return () => {
      window.removeEventListener('keydown', press);
      window.removeEventListener('keyup', release);
    };
  }, []);

  const name = (t: Track) => `${classes.get(t.class_id)?.name ?? 'Unknown'} ${t.number}`;

  return (
    <div className="flex min-h-0 grow flex-col lg:flex-row">
      <div className="flex min-h-[60vh] min-w-0 grow flex-col">
        <div className="flex flex-wrap items-center gap-2 border-b border-line bg-panel px-3 py-2">
          <Link
            to={`/projects/${project.id}/videos/${clip.video_id}`}
            className="link mr-1 max-w-52 truncate text-sm"
            title={clip.filename}
            onClick={() => void saving.flush()}
          >
            {clip.filename}
          </Link>
          <span className="text-sm">
            {clock(clip.start)} to {clock(clip.end)}
          </span>
          <span className="text-sm text-soft" role="status">
            {!readOnly && saving.text}
          </span>
          <div className="ml-auto flex items-center gap-1">
            {!readOnly && (
              <>
                <Icon label="Select (V)" on={tool === 'select'} onClick={() => setTool('select')}>
                  <MousePointer2 size={18} />
                </Icon>
                <Icon
                  label="Draw a new object (B)"
                  on={tool === 'box'}
                  onClick={() => setTool('box')}
                >
                  <Square size={18} />
                </Icon>
                <span className="mx-1 h-6 border-l border-line" />
                <Icon
                  label="Undo (Ctrl+Z)"
                  disabled={!state.past.length}
                  onClick={() => dispatch({ type: 'undo' })}
                >
                  <Undo2 size={18} />
                </Icon>
                <Icon
                  label="Redo (Ctrl+Shift+Z)"
                  disabled={!state.future.length}
                  onClick={() => dispatch({ type: 'redo' })}
                >
                  <Redo2 size={18} />
                </Icon>
              </>
            )}
            <Icon label="Move around (hold Space)" on={space} onClick={() => setSpace(!space)}>
              <Hand size={18} />
            </Icon>
            <Icon label="Zoom out (-)" onClick={() => canvas.current?.zoom(0.8)}>
              <Minus size={18} />
            </Icon>
            <Icon label="Zoom in (+)" onClick={() => canvas.current?.zoom(1.25)}>
              <Plus size={18} />
            </Icon>
            <Icon label="Show the whole picture (0)" onClick={() => canvas.current?.fit()}>
              <Maximize size={18} />
            </Icon>
            <Icon label="Keyboard shortcuts (?)" onClick={() => setHelp(true)}>
              <Keyboard size={18} />
            </Icon>
          </div>
        </div>
        <div className="min-h-0 grow">
          <Canvas
            ref={canvas}
            src={frameUrl(clip.id, frame)}
            alt={`Frame ${frame + 1} with ${plural(labels.length, 'object')}`}
            size={[clip.width, clip.height]}
            labels={labels}
            selected={chosenIndex === -1 ? null : chosenIndex}
            suggestions={[]}
            classes={classes}
            tool={tool}
            panning={space}
            readOnly={readOnly}
            activeColor={classes.get(classId)?.color ?? '#fff'}
            onAdd={(shape) => shape.type === 'box' && add(shape.geometry)}
            onSelect={(i) =>
              dispatch({ type: 'select', number: i === null ? null : here[i].track.number })
            }
            onReplace={(i, shape) => {
              if (shape.type !== 'box') return;
              const { number } = here[i].track;
              dispatch({ type: 'box', number, frame, box: shape.geometry });
            }}
            onAccept={() => undefined}
          />
        </div>
        <div className="space-y-2 border-t border-line bg-panel px-3 py-2">
          <div className="flex items-center gap-1">
            <Icon label="One frame back (Left)" disabled={!wanted} onClick={() => step(-1)}>
              <ChevronLeft size={18} />
            </Icon>
            <Icon
              label={playing ? 'Pause (P)' : 'Play (P)'}
              onClick={() => {
                if (!playing && wanted === last) go(0);
                setPlaying(!playing);
              }}
            >
              {playing ? <Pause size={18} /> : <Play size={18} />}
            </Icon>
            <Icon
              label="One frame forward (Right)"
              disabled={wanted === last}
              onClick={() => step(1)}
            >
              <ChevronRight size={18} />
            </Icon>
            <span className="ml-2 text-sm text-soft tabular-nums">
              Frame {frame + 1} of {clip.frames}, {clock(clip.start + frame / clip.fps, true)}
            </span>
            {failed && (
              <span className="ml-2 text-sm text-warn">This frame could not be loaded.</span>
            )}
          </div>
          <Timeline
            tracks={state.tracks}
            frames={clip.frames}
            frame={wanted}
            selected={state.selected}
            classes={classes}
            name={name}
            onSelect={select}
            onGo={(f) => {
              setPlaying(false);
              go(f);
            }}
          />
        </div>
      </div>

      <aside className="flex w-full shrink-0 flex-col gap-5 overflow-y-auto border-l border-line bg-panel p-4 lg:w-80">
        {saving.error && (
          <div className="space-y-2">
            <Problem error={saving.error} />
            {saving.conflict ? (
              <Button onClick={reload}>Reload this section</Button>
            ) : (
              <Button onClick={() => void saving.save()}>Save again</Button>
            )}
          </div>
        )}
        {notice && (
          <p role="alert" className="text-sm text-warn">
            {notice}
          </p>
        )}
        {tracking && (
          <section aria-labelledby="classes">
            <h2 id="classes" className="mb-2 text-sm">
              Class for new objects
            </h2>
            {!project.classes.length && (
              <p className="text-sm text-soft">Add classes in the project settings first.</p>
            )}
            <ul className="max-h-60 space-y-1 overflow-y-auto">
              {project.classes.map((c, i) => (
                <li key={c.id}>
                  <button
                    type="button"
                    aria-pressed={classId === c.id}
                    onClick={() => pickClass(c)}
                    className={`flex w-full items-center gap-2.5 rounded-md border px-2.5 py-1.5 text-left text-sm ${
                      classId === c.id
                        ? 'border-accent bg-raised'
                        : 'border-transparent hover:bg-raised'
                    }`}
                  >
                    <span
                      className="size-3 shrink-0 rounded-full"
                      style={{ backgroundColor: c.color }}
                    />
                    <span className="grow truncate">{c.name}</span>
                    {i < 9 && <kbd className="text-xs text-soft">{i + 1}</kbd>}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
        {!readOnly && (
          <>
            <Chosen
              track={chosen}
              others={state.tracks}
              frame={frame}
              name={name}
              dispatch={dispatch}
            />
            <Automatic
              clip={clip}
              onFound={(tracks) => {
                dispatch({ type: 'found', tracks });
                setTool('select');
              }}
            />
          </>
        )}
        {can('annotator') && (
          <UseFrames project={project} clip={clip} tracks={state.tracks} save={saving.flush} />
        )}
      </aside>

      {help && (
        <Dialog title="Keyboard shortcuts" onClose={() => setHelp(false)}>
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
            {SHORTCUTS.map(([key, text]) => (
              <div key={key} className="contents">
                <dt className="font-mono text-accent">{key}</dt>
                <dd>{text}</dd>
              </div>
            ))}
          </dl>
        </Dialog>
      )}
    </div>
  );
}

/** When each object is there. The marks are the frames someone or a model has set. */
function Timeline({
  tracks,
  frames,
  frame,
  selected,
  classes,
  name,
  onSelect,
  onGo,
}: {
  tracks: Track[];
  frames: number;
  frame: number;
  selected: number | null;
  classes: Map<string, LabelClass>;
  name: (track: Track) => string;
  onSelect: (track: Track) => void;
  onGo: (frame: number) => void;
}) {
  const at = (f: number) => `${(f / Math.max(1, frames - 1)) * 100}%`;
  return (
    <div className="grid grid-cols-[7rem_1fr] gap-x-3">
      <span className="text-sm text-soft">{plural(tracks.length, 'object')}</span>
      <input
        type="range"
        aria-label="Frame"
        aria-valuetext={`Frame ${frame + 1}`}
        className="w-full accent-accent"
        min={0}
        max={frames - 1}
        value={frame}
        onChange={(e) => onGo(Number(e.target.value))}
      />
      <ul aria-label="Objects" className="col-span-2 max-h-36 overflow-y-auto">
        {tracks.map((t) => {
          const color = classes.get(t.class_id)?.color ?? '#fff';
          const on = t.number === selected;
          return (
            <li key={t.number} className="grid grid-cols-[7rem_1fr] items-center gap-x-3">
              <button
                type="button"
                aria-pressed={on}
                onClick={() => onSelect(t)}
                className={`truncate rounded px-1.5 py-0.5 text-left text-sm ${on ? 'bg-raised text-ink' : 'text-soft hover:bg-raised'}`}
              >
                {name(t)}
              </button>
              {/* The thumb of the slider above does not reach the edges, so neither do these. */}
              <div aria-hidden className="relative mx-2 h-5" onClick={() => onSelect(t)}>
                {visible(t, frames).map(([from, to]) => (
                  <span
                    key={from}
                    className="absolute top-2 h-1 rounded"
                    style={{
                      left: at(from),
                      width: `calc(${at(to - from)} + 2px)`,
                      backgroundColor: color,
                      opacity: on ? 1 : 0.6,
                    }}
                  />
                ))}
                {t.keyframes.map((k) => (
                  <button
                    type="button"
                    tabIndex={-1}
                    aria-label={`Frame ${k.frame + 1}`}
                    key={k.frame}
                    className={`absolute top-1 size-3 -translate-x-1/2 cursor-pointer rounded-full border-2 ${k.source === 'manual' && k.box ? '' : 'bg-panel!'}`}
                    style={{ left: at(k.frame), backgroundColor: color, borderColor: color }}
                    onClick={(e) => {
                      e.stopPropagation();
                      onSelect(t);
                      onGo(k.frame); // after selecting, which can go elsewhere
                    }}
                  />
                ))}
                <span className="absolute top-0 h-5 w-px bg-ink" style={{ left: at(frame) }} />
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** What can be done with the selected object. */
function Chosen({
  track,
  others,
  frame,
  name,
  dispatch,
}: {
  track: Track | undefined;
  others: Track[];
  frame: number;
  name: (track: Track) => string;
  dispatch: React.Dispatch<Parameters<typeof tracksEditor>[1]>;
}) {
  if (!track) {
    return (
      <section aria-labelledby="object">
        <h2 id="object" className="mb-1 text-sm">
          How to track an object
        </h2>
        <p className="text-sm text-soft">
          Draw a box around it. Then go some frames forward and move the box to where the object is
          now. The frames in between are filled in.
        </p>
      </section>
    );
  }
  const { number, keyframes } = track;
  const key = keyframes.find((k) => k.frame === frame);
  const box = boxAt(track, frame);
  const earlier = keyframes.findLast((k) => k.box && k.frame < frame)?.box;
  const started = keyframes[0].frame < frame;
  return (
    <section aria-labelledby="object" className="space-y-2">
      <h2 id="object" className="text-sm">
        {name(track)}
      </h2>
      <p className="text-sm text-soft">
        {key
          ? key.box
            ? 'The box was set in this frame.'
            : 'Gone from this frame on.'
          : box
            ? 'The box is filled in. Move it if it is not right.'
            : 'Not in this frame.'}
      </p>
      <div className="flex flex-wrap gap-2">
        {box && started && (
          <>
            <Button onClick={() => dispatch({ type: 'end', number, frame })}>Gone from here</Button>
            <Button onClick={() => dispatch({ type: 'split', number, frame })}>
              Other object from here
            </Button>
          </>
        )}
        {!box && earlier && (
          <Button onClick={() => dispatch({ type: 'box', number, frame, box: earlier })}>
            Back from here
          </Button>
        )}
        {key && keyframes.length > 1 && (
          <Button onClick={() => dispatch({ type: 'forget', number, frame })}>
            {key.box ? 'Forget this position' : 'Not gone'}
          </Button>
        )}
        <Button look="danger" onClick={() => dispatch({ type: 'remove', number })}>
          <Trash2 size={15} aria-hidden /> Delete object
        </Button>
      </div>
      {others.length > 1 && (
        <Field label="Same object as">
          {(p) => (
            <select
              {...p}
              className="input"
              value=""
              onChange={(e) => dispatch({ type: 'join', number, other: Number(e.target.value) })}
            >
              <option value="">Choose to join them</option>
              {others
                .filter((t) => t !== track)
                .map((t) => (
                  <option key={t.number} value={t.number}>
                    {name(t)}
                  </option>
                ))}
            </select>
          )}
        </Field>
      )}
    </section>
  );
}

/** Follows a job of this section, and calls back once when it has finished well. */
function useSectionJob(onDone: (job: Job) => void) {
  const [id, setId] = useState<string | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const job = useJob(id).data;
  const done = useRef(onDone);
  useEffect(() => {
    done.current = onDone;
  });
  useEffect(() => {
    if (job?.status === 'succeeded') done.current(job);
  }, [job?.id, job?.status]); // eslint-disable-line react-hooks/exhaustive-deps
  const start = async (action: () => Promise<Job>) => {
    setError(null);
    try {
      setId((await action()).id);
    } catch (e) {
      setError(e as Error);
    }
  };
  const problem = error ?? (job?.status === 'failed' ? new Error(job.error) : null);
  return { start, job, error: problem, busy: !!id && (!job || isActive(job)) };
}

function Working({ job, what }: { job?: Job; what: string }) {
  return (
    <div className="space-y-1.5">
      <Progress value={job?.progress ?? 0} label={what} />
      <p role="status" className="text-sm text-soft">
        {job?.message || 'Waiting for a worker'}
      </p>
    </div>
  );
}

function Automatic({
  clip,
  onFound,
}: {
  clip: ClipDetail;
  onFound: (tracks: Omit<Track, 'number'>[]) => void;
}) {
  const [result, setResult] = useState('');
  const work = useSectionJob((job) => {
    get<Omit<Track, 'number'>[]>(`/clips/${clip.id}/found/${job.id}`).then(
      (tracks) => {
        onFound(tracks);
        setResult(
          tracks.length
            ? `The model followed ${plural(tracks.length, 'object')}. Those you had already tracked were not added again. Check them and correct what is wrong.`
            : 'The model found nothing in this section.',
        );
      },
      (e: Error) => setResult(e.message),
    );
  });
  return (
    <section aria-labelledby="automatic" className="space-y-2">
      <h2 id="automatic" className="text-sm">
        Track automatically
      </h2>
      {!clip.can_track ? (
        <p className="text-sm text-soft">
          Once this project has a trained model, it can do most of this for you.
        </p>
      ) : work.busy ? (
        <Working job={work.job} what="Section tracked" />
      ) : (
        <>
          {result && (
            <p role="status" className="text-sm">
              {result}
            </p>
          )}
          <Button
            onClick={() => {
              setResult('');
              void work.start(() => post<Job>(`/clips/${clip.id}/track`));
            }}
          >
            <Sparkles size={16} aria-hidden /> Track with your model
          </Button>
        </>
      )}
      <Problem error={work.error} />
    </section>
  );
}

function UseFrames({
  project,
  clip,
  tracks,
  save,
}: {
  project: ProjectDetail;
  clip: ClipDetail;
  tracks: Track[];
  save: () => Promise<boolean>;
}) {
  const client = useQueryClient();
  const tracking = project.task === 'detect';
  const second = Math.max(1, Math.round(clip.fps));
  const [every, setEvery] = useState(second);
  const work = useSectionJob(() => {
    void client.invalidateQueries({ queryKey: ['project', project.id] });
  });
  const options = [...new Set([1, 2, 5, 10, second, 5 * second, 10 * second])]
    .filter((n) => n < clip.frames)
    .sort((a, b) => a - b);
  const count = Math.ceil(clip.frames / every);
  const result = work.job?.status === 'succeeded' ? work.job.result : null;
  const start = (labeled: boolean) =>
    work.start(async () => {
      if (!(await save())) throw new Error('Save your tracks first.');
      return post<Job>(`/clips/${clip.id}/use`, { every, labeled });
    });
  return (
    <section aria-labelledby="use" className="mt-auto space-y-3 border-t border-line pt-4">
      <h2 id="use" className="text-sm">
        Use these frames for training
      </h2>
      <Field
        label="How many"
        help={
          tracking
            ? 'Track every object first. A frame without a box teaches the model that nothing is there.'
            : 'You can then label them like any other image.'
        }
      >
        {(p) => (
          <select
            {...p}
            className="input"
            value={every}
            onChange={(e) => setEvery(Number(e.target.value))}
          >
            {options.map((n) => (
              <option key={n} value={n}>
                {`${n === 1 ? 'Every frame' : n % second ? `Every ${n} frames` : `One every ${n === second ? 'second' : plural(n / second, 'second')}`} (${Math.ceil(clip.frames / n)})`}
              </option>
            ))}
          </select>
        )}
      </Field>
      {work.busy ? (
        <Working job={work.job} what="Frames added" />
      ) : (
        <div className="space-y-2">
          {tracking && (
            <Button
              look="primary"
              className="w-full"
              disabled={!tracks.length}
              onClick={() => void start(true)}
            >
              {`Add ${plural(count, 'labeled image')}`}
            </Button>
          )}
          <Button
            look={tracking ? 'quiet' : 'primary'}
            className="w-full"
            onClick={() => void start(false)}
          >
            Add without labels
          </Button>
        </div>
      )}
      {result && (
        <p role="status" className="text-sm">
          {`Added ${plural(Number(result.added), 'image')}.`}
          {Number(result.updated) > 0 &&
            ` ${plural(Number(result.updated), 'image')} from before ${Number(result.updated) === 1 ? 'was' : 'were'} already there${tracks.length ? ' and got the new labels' : ''}.`}
          {Number(result.kept) > 0 &&
            ` ${plural(Number(result.kept), 'image')} changed by hand stayed as they are.`}{' '}
          <Link className="link" to={`/projects/${project.id}`}>
            Go to images
          </Link>
        </p>
      )}
      <Problem error={work.error} />
    </section>
  );
}
