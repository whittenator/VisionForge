import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ArrowLeft,
  ArrowRight,
  Circle,
  Hand,
  Keyboard,
  Maximize,
  Minus,
  MousePointer2,
  Pentagon,
  Plus,
  Redo2,
  Sparkles,
  Square,
  Trash2,
  Undo2,
} from 'lucide-react';
import {
  useCallback,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router';
import { Canvas, type CanvasHandle, type Tool } from '../components/Canvas';
import {
  Badge,
  Button,
  Dialog,
  Empty,
  LinkButton,
  Loaded,
  Loading,
  Problem,
} from '../components/ui';
import { ApiError, fileUrl, get, post, put } from '../lib/api';
import { useAuth } from '../lib/auth';
import { editor, emptyEditor } from '../lib/editor';
import { percent, plural } from '../lib/format';
import { useProject } from '../lib/queries';
import type {
  ImageDetail,
  Item,
  Job,
  Label,
  LabelClass,
  NamedItem,
  ProjectDetail,
  Shape,
} from '../lib/types';

const AUTOSAVE_MS = 700;
const SHORTCUTS: [string, string][] = [
  ['1 to 9', 'Choose a class, or change the selected label'],
  ['B / P / O', 'Draw a box, an outline or a point'],
  ['V', 'Select and move'],
  ['Enter', 'Finish the outline, or save as done and go on'],
  ['Backspace', 'Remove the last outline point, or the selected label'],
  ['Esc', 'Cancel drawing, or clear the selection'],
  ['A', 'Accept all suggestions'],
  ['Ctrl+Z / Ctrl+Shift+Z', 'Undo and redo'],
  ['Left / Right', 'Previous and next image'],
  ['Space and drag', 'Move around'],
  ['Mouse wheel, + and -', 'Zoom'],
  ['0', 'Show the whole image'],
];

/** Opens the first image that still needs labels. */
export function LabelStart() {
  const { projectId = '' } = useParams();
  const [params] = useSearchParams();
  const round = params.get('round');
  const navigate = useNavigate();
  const next = useQuery({
    queryKey: ['next', projectId, round],
    queryFn: () =>
      get<{ id: string | null }>(
        `/projects/${projectId}/next-image${round ? `?round_id=${round}` : ''}`,
      ),
    gcTime: 0,
  });
  const id = next.data?.id;
  useEffect(() => {
    if (id) {
      void navigate(`/projects/${projectId}/label/${id}${round ? `?round=${round}` : ''}`, {
        replace: true,
      });
    }
  }, [id, navigate, projectId, round]);
  if (next.error) return <Problem error={next.error} />;
  if (!next.data || id) return <Loading />;
  return <AllDone projectId={projectId} round={round} />;
}

function AllDone({ projectId, round }: { projectId: string; round: string | null }) {
  return (
    <Empty title={round ? 'This round is finished' : 'Everything is labeled'}>
      <p>
        {round
          ? 'Train again to see how much these images helped.'
          : 'There are no images waiting for labels.'}
      </p>
      <div className="flex justify-center gap-2">
        <LinkButton look="primary" to={`/projects/${projectId}/${round ? 'results' : 'train'}`}>
          {round ? 'Go to results' : 'Go to training'}
        </LinkButton>
        <LinkButton to={`/projects/${projectId}`}>Back to images</LinkButton>
      </div>
    </Empty>
  );
}

export function LabelPage() {
  const { projectId = '', imageId = '' } = useParams();
  const project = useProject(projectId);
  const image = useQuery({
    queryKey: ['image', imageId],
    queryFn: () => get<ImageDetail>(`/images/${imageId}`),
    staleTime: Infinity, // reloading would overwrite what is being drawn
    gcTime: 0,
  });
  return (
    <div className="flex h-full flex-col">
      <Loaded query={project}>
        {(p) => (
          <Loaded query={image}>
            {(i) => (
              <Editor
                key={`${i.id}-${i.revision}`}
                project={p}
                image={i}
                reload={() => void image.refetch()}
              />
            )}
          </Loaded>
        )}
      </Loaded>
    </div>
  );
}

function Editor({
  project,
  image,
  reload,
}: {
  project: ProjectDetail;
  image: ImageDetail;
  reload: () => void;
}) {
  const { can } = useAuth();
  const navigate = useNavigate();
  const client = useQueryClient();
  const [params] = useSearchParams();
  const round = params.get('round');
  const readOnly = !can('annotator');
  const drawing: Tool = project.task === 'segment' ? 'polygon' : 'box';
  const classify = project.task === 'classify';

  const [state, dispatch] = useReducer(editor, { ...emptyEditor, labels: image.labels });
  const [tool, setTool] = useState<Tool>(readOnly ? 'select' : drawing);
  const [space, setSpace] = useState(false);
  const [classId, setClassId] = useState(() => rememberedClass(project));
  const [help, setHelp] = useState(false);
  const [suggested, setSuggested] = useState<Item[]>(
    image.labels.length ? [] : (image.suggestions?.items ?? []),
  );
  const [suggesting, setSuggesting] = useState(false);
  const [notice, setNotice] = useState('');
  const canvas = useRef<CanvasHandle>(null);
  const classes = useMemo(() => new Map(project.classes.map((c) => [c.id, c])), [project.classes]);

  const saving = useSaving(image, state.labels, state.version, readOnly);

  const go = useCallback(
    async (direction: 'next' | 'previous' | 'todo') => {
      const query = new URLSearchParams({ after: image.id });
      if (direction !== 'todo') query.set('todo', 'false');
      if (direction === 'previous') query.set('back', 'true');
      if (round) query.set('round_id', round);
      const { id } = await get<{ id: string | null }>(
        `/projects/${project.id}/next-image?${query}`,
      );
      const suffix = round ? `?round=${round}` : '';
      if (id) await navigate(`/projects/${project.id}/label/${id}${suffix}`);
      else if (direction === 'todo') await navigate(`/projects/${project.id}/label${suffix}`);
      else setNotice(`This is the ${direction === 'next' ? 'last' : 'first'} image.`);
    },
    [image.id, navigate, project.id, round],
  );

  const attempt = async (action: () => Promise<unknown>) => {
    setNotice('');
    try {
      await action();
    } catch (e) {
      setNotice(e instanceof Error ? e.message : 'Something went wrong.');
    }
  };
  const travel = (direction: 'next' | 'previous') =>
    attempt(async () => {
      if (await saving.flush()) await go(direction);
    });
  const done = () =>
    attempt(async () => {
      if (!(await saving.save(true))) return;
      void client.invalidateQueries({ queryKey: ['project', project.id] });
      await go('todo');
    });

  const add = (shape: Shape) => {
    if (!classId) {
      setNotice('Add a class first, so you can say what this is.');
      return;
    }
    dispatch({ type: 'add', labels: [{ ...shape, class_id: classId, source: 'manual' } as Label] });
  };
  const pickClass = (c: LabelClass) => {
    setClassId(c.id);
    sessionStorage.setItem(`class-${project.id}`, c.id);
    if (readOnly) return;
    if (classify) {
      setSuggested([]);
      const label: Label = { type: 'tag', geometry: {}, class_id: c.id, source: 'manual' };
      dispatch({ type: 'set', labels: [label] });
    } else if (state.selected !== null) {
      const label = { ...state.labels[state.selected], class_id: c.id, source: 'manual' as const };
      dispatch({ type: 'replace', index: state.selected, label });
    }
  };
  const accept = (indexes: number[]) => {
    const labels = indexes.map((i) => {
      const { type, geometry, class_id } = suggested[i];
      return { type, geometry, class_id, source: 'model' } as Label;
    });
    if (classify) dispatch({ type: 'set', labels: labels.slice(0, 1) });
    else dispatch({ type: 'add', labels });
    setSuggested(classify ? [] : suggested.filter((_, i) => !indexes.includes(i)));
  };
  const suggest = () =>
    attempt(async () => {
      setSuggesting(true);
      try {
        const job = await post<Job>(`/images/${image.id}/suggest`);
        const items = await prediction(job.id);
        const usable = items.filter((i) => classes.has(i.class_id));
        setSuggested(classify ? usable.slice(0, 1) : usable);
        if (!usable.length) setNotice('The model found nothing in this image.');
      } finally {
        setSuggesting(false);
      }
    });

  const keys = (e: KeyboardEvent) => {
    if (help || (e.target as HTMLElement).closest('input, textarea, select, dialog')) return;
    if (e.key === ' ') {
      if ((e.target as HTMLElement).closest('button, a')) return;
      e.preventDefault();
      setSpace(true);
      return;
    }
    const key = e.key.toLowerCase();
    const command = e.ctrlKey || e.metaKey;
    const act = (action: () => void) => {
      e.preventDefault();
      action();
    };
    if (command) {
      if (readOnly) return;
      if (key === 'z') act(() => dispatch({ type: e.shiftKey ? 'redo' : 'undo' }));
      else if (key === 'y') act(() => dispatch({ type: 'redo' }));
      return;
    }
    if (e.altKey) return;
    if (key === 'arrowright') return act(() => void travel('next'));
    if (key === 'arrowleft') return act(() => void travel('previous'));
    if (key === '+' || key === '=') return act(() => canvas.current?.zoom(1.25));
    if (key === '-') return act(() => canvas.current?.zoom(0.8));
    if (key === '0') return act(() => canvas.current?.fit());
    if (key === '?') return act(() => setHelp(true));
    if (key === 'escape') {
      if (!canvas.current?.draft('cancel')) dispatch({ type: 'select', index: null });
      return;
    }
    if (readOnly) return;
    if (/^[1-9]$/.test(key)) {
      const c = project.classes[Number(key) - 1];
      if (c) act(() => pickClass(c));
    } else if (key === 'enter') {
      // On a focused button, Enter should press that button.
      if ((e.target as HTMLElement).closest('button, a, summary')) return;
      act(() => {
        if (!canvas.current?.draft('finish')) void done();
      });
    } else if (key === 'backspace' || key === 'delete') {
      act(() => {
        if (canvas.current?.draft('back')) return;
        if (state.selected !== null) dispatch({ type: 'remove', index: state.selected });
      });
    } else if (key === 'a' && suggested.length) act(() => accept(suggested.map((_, i) => i)));
    else if (key === 'v') setTool('select');
    else if (key === 'b' && project.task === 'detect') setTool('box');
    else if (key === 'p' && project.task === 'segment') setTool('polygon');
    else if (key === 'o' && !classify) setTool('point');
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

  const tag = classify ? state.labels[0]?.class_id : undefined;
  const nothing = !state.labels.length;
  const back = `/projects/${project.id}`;

  return (
    <div className="flex min-h-0 grow flex-col lg:flex-row">
      <div className="flex min-h-[50vh] min-w-0 grow flex-col">
        <div className="flex flex-wrap items-center gap-2 border-b border-line bg-panel px-3 py-2">
          <Link to={back} className="link mr-1 text-sm" onClick={() => void saving.flush()}>
            Images
          </Link>
          <span className="max-w-52 truncate text-sm" title={image.filename}>
            {image.filename}
          </span>
          <Badge tone={saving.done ? 'good' : 'plain'}>{saving.done ? 'Done' : 'Not done'}</Badge>
          <span className="text-sm text-soft" role="status">
            {!readOnly && saving.text}
          </span>
          <div className="ml-auto flex items-center gap-1">
            {!readOnly && !classify && (
              <>
                <Icon label="Select (V)" on={tool === 'select'} onClick={() => setTool('select')}>
                  <MousePointer2 size={18} />
                </Icon>
                {project.task === 'segment' ? (
                  <Icon
                    label="Draw an outline (P)"
                    on={tool === 'polygon'}
                    onClick={() => setTool('polygon')}
                  >
                    <Pentagon size={18} />
                  </Icon>
                ) : (
                  <Icon label="Draw a box (B)" on={tool === 'box'} onClick={() => setTool('box')}>
                    <Square size={18} />
                  </Icon>
                )}
                <Icon
                  label="Mark a point (O)"
                  on={tool === 'point'}
                  onClick={() => setTool('point')}
                >
                  <Circle size={14} />
                </Icon>
                <span className="mx-1 h-6 border-l border-line" />
              </>
            )}
            {!readOnly && (
              <>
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
            <Icon label="Show the whole image (0)" onClick={() => canvas.current?.fit()}>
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
            src={fileUrl(image.id)}
            alt={`${image.filename} with ${plural(state.labels.length, 'label')}`}
            size={[image.width, image.height]}
            labels={classify ? [] : state.labels}
            selected={state.selected}
            suggestions={classify ? [] : suggested}
            classes={classes}
            tool={classify ? 'select' : tool}
            panning={space}
            readOnly={readOnly}
            activeColor={classes.get(classId)?.color ?? '#fff'}
            onAdd={add}
            onSelect={(index) => dispatch({ type: 'select', index })}
            onReplace={(index, shape) =>
              dispatch({
                type: 'replace',
                index,
                label: { ...state.labels[index], ...shape, source: 'manual' } as Label,
              })
            }
            onAccept={(i) => accept([i])}
          />
        </div>
      </div>

      <aside className="flex w-full shrink-0 flex-col gap-5 overflow-y-auto border-l border-line bg-panel p-4 lg:w-80">
        {image.review === 'rejected' && (
          <div className="rounded-md border border-warn/60 bg-warn/10 p-3 text-sm">
            <p className="font-medium text-warn">Sent back for changes</p>
            {image.review_note && <p className="mt-1">{image.review_note}</p>}
          </div>
        )}
        {saving.error && (
          <div className="space-y-2">
            <Problem error={saving.error} />
            {saving.conflict ? (
              <Button onClick={reload}>Reload this image</Button>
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

        <section aria-labelledby="classes">
          <h2 id="classes" className="mb-2 text-sm">
            {classify ? 'What does the image show?' : 'Class for new labels'}
          </h2>
          {project.classes.length === 0 && (
            <p className="text-sm text-soft">
              No classes yet.{' '}
              {can('developer') && (
                <Link className="link" to={`${back}/settings`}>
                  Add classes
                </Link>
              )}
            </p>
          )}
          <ul className="space-y-1">
            {project.classes.map((c, i) => {
              const on = classify ? tag === c.id : classId === c.id;
              return (
                <li key={c.id}>
                  <button
                    type="button"
                    aria-pressed={on}
                    onClick={() => pickClass(c)}
                    className={`flex w-full items-center gap-2.5 rounded-md border px-2.5 py-1.5 text-left text-sm ${
                      on ? 'border-accent bg-raised' : 'border-transparent hover:bg-raised'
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
              );
            })}
          </ul>
        </section>

        {!readOnly && (suggested.length > 0 || project.next.step !== 'add') && (
          <section aria-labelledby="suggestions" className="space-y-2">
            <h2 id="suggestions" className="text-sm">
              Suggestions
            </h2>
            {suggested.length > 0 ? (
              <>
                <p className="text-sm text-soft">
                  {classify
                    ? `Looks like ${classes.get(suggested[0].class_id)?.name} (${percent(suggested[0].score)} sure).`
                    : 'Dashed shapes come from your model. Click one to accept it.'}
                </p>
                <div className="flex gap-2">
                  <Button onClick={() => accept(suggested.map((_, i) => i))}>
                    {classify ? 'Accept' : `Accept all ${suggested.length}`}
                  </Button>
                  <Button look="quiet" onClick={() => setSuggested([])}>
                    Dismiss
                  </Button>
                </div>
              </>
            ) : (
              <Button busy={suggesting} onClick={() => void suggest()}>
                <Sparkles size={16} aria-hidden /> Suggest labels
              </Button>
            )}
          </section>
        )}

        {!classify && (
          <section aria-labelledby="labels" className="min-h-0">
            <h2 id="labels" className="mb-2 text-sm">
              Labels on this image ({state.labels.length})
            </h2>
            <ul className="max-h-64 space-y-1 overflow-y-auto">
              {state.labels.map((l, i) => (
                <li key={i} className="flex items-center gap-1">
                  <button
                    type="button"
                    aria-pressed={state.selected === i}
                    onClick={() => {
                      setTool('select');
                      dispatch({ type: 'select', index: i });
                    }}
                    className={`flex grow items-center gap-2 rounded px-2 py-1 text-left text-sm ${
                      state.selected === i ? 'bg-raised' : 'hover:bg-raised'
                    }`}
                  >
                    <span
                      className="size-2.5 rounded-full"
                      style={{ backgroundColor: classes.get(l.class_id)?.color }}
                    />
                    {classes.get(l.class_id)?.name}
                    {l.type === 'point' && <span className="text-soft">point</span>}
                  </button>
                  {!readOnly && (
                    <button
                      type="button"
                      aria-label={`Delete label ${i + 1}, ${classes.get(l.class_id)?.name}`}
                      onClick={() => dispatch({ type: 'remove', index: i })}
                      className="rounded p-1.5 text-soft hover:bg-raised hover:text-bad"
                    >
                      <Trash2 size={15} aria-hidden />
                    </button>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}

        <div className="mt-auto space-y-2 border-t border-line pt-4">
          {!readOnly && (
            <Button
              look="primary"
              className="w-full"
              busy={saving.busy === 'done'}
              disabled={classify && !tag}
              onClick={() => void done()}
            >
              {nothing && !classify ? 'Nothing here, next' : 'Done and next'}
            </Button>
          )}
          <div className="flex gap-2">
            <Button className="grow" onClick={() => void travel('previous')}>
              <ArrowLeft size={16} aria-hidden /> Previous
            </Button>
            <Button className="grow" onClick={() => void travel('next')}>
              Next <ArrowRight size={16} aria-hidden />
            </Button>
          </div>
        </div>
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

function rememberedClass(project: ProjectDetail): string {
  const saved = sessionStorage.getItem(`class-${project.id}`);
  return project.classes.find((c) => c.id === saved)?.id ?? project.classes[0]?.id ?? '';
}

/** Wait for a prediction and return what it found. */
export async function prediction(jobId: string): Promise<NamedItem[]> {
  for (let i = 0; i < 240; i += 1) {
    const result = await get<{ status: string; error: string; items: NamedItem[] }>(
      `/predictions/${jobId}`,
    );
    if (result.status === 'succeeded') return result.items;
    if (result.status === 'failed') throw new Error(result.error);
    if (result.status === 'cancelled') throw new Error('The prediction was stopped.');
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error('No worker has picked this up. Check that one is online under Workers.');
}

/** Saves changes shortly after they are made, one request at a time. */
function useSaving(image: ImageDetail, labels: Label[], version: number, readOnly: boolean) {
  const [error, setError] = useState<Error | null>(null);
  const [busy, setBusy] = useState<'auto' | 'done' | null>(null);
  const [done, setDone] = useState(image.status === 'labeled');
  const [savedVersion, setSavedVersion] = useState(0);
  const revision = useRef(image.revision);
  const chain = useRef<Promise<boolean>>(Promise.resolve(true));
  const latest = useRef({ labels, version, saved: 0, done: image.status === 'labeled' });
  useEffect(() => {
    latest.current.labels = labels;
    latest.current.version = version;
  });

  const send = useCallback(
    async (finish?: boolean): Promise<boolean> => {
      const now = latest.current;
      if (!finish && now.version === now.saved) return true;
      const sent = now.version;
      setBusy(finish ? 'done' : 'auto');
      try {
        const saved = await put<{ revision: number; status: string }>(
          `/images/${image.id}/labels`,
          {
            labels: now.labels,
            revision: revision.current,
            // Changing a finished image keeps it finished.
            done: finish || now.done,
          },
        );
        revision.current = saved.revision;
        latest.current.saved = sent;
        latest.current.done = saved.status === 'labeled';
        setDone(saved.status === 'labeled');
        setSavedVersion(sent);
        setError(null);
        return true;
      } catch (e) {
        setError(e instanceof Error ? e : new Error('Could not save.'));
        return false;
      } finally {
        setBusy(null);
      }
    },
    [image.id],
  );
  const save = useCallback(
    (finish?: boolean) => {
      chain.current = chain.current.then(() => send(finish));
      return chain.current;
    },
    [send],
  );

  const conflict = error instanceof ApiError && error.status === 409;
  useEffect(() => {
    if (readOnly || conflict || version === savedVersion) return;
    const timer = setTimeout(() => void save(), AUTOSAVE_MS);
    return () => clearTimeout(timer);
  }, [version, savedVersion, save, readOnly, conflict]);

  // Leaving the page must not lose the last change.
  useEffect(() => {
    if (readOnly) return;
    const warn = (e: BeforeUnloadEvent) => {
      if (latest.current.version !== latest.current.saved) {
        void save();
        e.preventDefault();
      }
    };
    window.addEventListener('beforeunload', warn);
    return () => {
      window.removeEventListener('beforeunload', warn);
      void save();
    };
  }, [save, readOnly]);

  const text = error ? 'Not saved' : busy ? 'Saving' : version === savedVersion ? 'Saved' : '';
  const flush = () => (readOnly ? Promise.resolve(true) : save());
  return { save, flush, error, conflict, busy, done, text };
}

function Icon({
  label,
  on,
  children,
  ...rest
}: {
  label: string;
  on?: boolean;
  disabled?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      aria-pressed={on}
      className={`rounded-md p-2 disabled:opacity-40 ${on ? 'bg-accent text-page' : 'text-soft hover:bg-raised hover:text-ink'}`}
      {...rest}
    >
      {children}
    </button>
  );
}
