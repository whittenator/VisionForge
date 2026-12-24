import { useQuery } from '@tanstack/react-query';
import { ArrowDown, ArrowUp, Download, Upload } from 'lucide-react';
import { useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router';
import { Rounds } from '../components/Rounds';
import { ShapesOnImage, type DrawnShape } from '../components/Shapes';
import {
  Badge,
  Button,
  Confirm,
  Dialog,
  DownloadLink,
  Empty,
  Field,
  Loaded,
  Loading,
  Problem,
} from '../components/ui';
import { del, fileUrl, get, patch, post, thumbUrl, upload } from '../lib/api';
import { useAuth } from '../lib/auth';
import { bytes, percent, plural } from '../lib/format';
import { isActive, useChange, useJob, useModels } from '../lib/queries';
import type {
  ClassScore,
  Evaluation,
  Job,
  Mistake,
  Model,
  NamedItem,
  Project,
  Snapshot,
} from '../lib/types';
import { prediction } from './Label';
import { useShared } from './ProjectLayout';

const FOUND = '#5fd38d';
const MISSED = '#ffc76b';
const WRONG = '#ff9a8f';

export function Results() {
  const { project } = useShared();
  const { modelId } = useParams();
  const navigate = useNavigate();
  const models = useModels(project.id);
  return (
    <Loaded query={models}>
      {(rows) => {
        if (!rows.length) {
          return (
            <Empty title="No results yet">
              Train a model, and you will see here how well it does and where it goes wrong.
            </Empty>
          );
        }
        const model = rows.find((m) => m.id === modelId) ?? rows[0];
        return (
          <div className="space-y-8">
            <div className="flex flex-wrap items-end gap-3">
              <Field label="Model">
                {(p) => (
                  <select
                    {...p}
                    className="input w-auto max-w-72"
                    value={model.id}
                    onChange={(e) =>
                      void navigate(`/projects/${project.id}/results/${e.target.value}`)
                    }
                  >
                    {rows.map((m, i) => (
                      <option key={m.id} value={m.id}>
                        {m.name}
                        {i === 0 ? ' (newest)' : ''}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
              <ModelActions key={model.id} model={model} />
            </div>
            <ModelReport key={model.id} model={model} others={rows} project={project} />
            <Rounds project={project} />
          </div>
        );
      }}
    </Loaded>
  );
}

function ModelReport({
  model,
  others,
  project,
}: {
  model: Model;
  others: Model[];
  project: Project;
}) {
  const scores = model.scores.filter((s) => s.split === 'test');
  const [chosen, setChosen] = useState('');
  const score = scores.find((s) => s.id === chosen) ?? scores[0];
  const report = useQuery({
    queryKey: ['evaluation', score?.id],
    queryFn: () => get<Evaluation>(`/evaluations/${score.id}`),
    enabled: !!score,
  });
  // Only scores on the same version of the images can be compared.
  const rival = others
    .filter((m) => m.id !== model.id)
    .map((m) => ({
      name: m.name,
      score: m.scores.find((s) => s.split === 'test' && s.version === score?.version),
    }))
    .find((r) => r.score);
  if (!score) return <p className="text-soft">This model has not been scored yet.</p>;
  return (
    <div className="space-y-8">
      <Loaded query={report}>
        {({ metrics: m, mistakes }) => {
          const difference = rival ? m.primary - rival.score!.primary : 0;
          return (
            <>
              <section aria-label="Summary" className="grid gap-4 md:grid-cols-3">
                <div className="card">
                  <p className="text-sm text-soft">
                    {model.task === 'classify' ? 'Correct answers' : 'Overall score'}
                  </p>
                  <p className="mt-1 text-4xl font-semibold">{percent(m.primary)}</p>
                  {rival && (
                    <p
                      className={`mt-2 flex items-center gap-1 text-sm ${Math.abs(difference) < 0.005 ? 'text-soft' : difference > 0 ? 'text-good' : 'text-bad'}`}
                    >
                      {difference >= 0.005 && <ArrowUp size={15} aria-hidden />}
                      {difference <= -0.005 && <ArrowDown size={15} aria-hidden />}
                      {Math.abs(difference) < 0.005
                        ? `The same as ${rival.name}`
                        : `${Math.abs(difference * 100).toFixed(0)} points ${difference > 0 ? 'better' : 'worse'} than ${rival.name}`}
                    </p>
                  )}
                </div>
                <div className="card md:col-span-2">
                  <p className="text-sm text-soft">In plain words</p>
                  <p className="mt-2 text-lg">
                    {model.task === 'classify'
                      ? `It sorts ${m.found} of ${plural(m.images, 'image')} correctly.`
                      : `It finds ${m.found} of ${plural(m.labels, 'object')}, and ${percent(m.precision)} of what it marks is right.`}
                  </p>
                  <p className="mt-2 text-sm text-soft">
                    Measured on {plural(m.images, 'image')} it never saw during training.
                    {m.images < 30 &&
                      ' That is a small number, so expect this score to move as you add images.'}
                  </p>
                  {scores.length > 1 && (
                    <label className="mt-3 flex items-center gap-2 text-sm">
                      Images from
                      <select
                        className="input w-auto py-1"
                        value={score.id}
                        onChange={(e) => setChosen(e.target.value)}
                      >
                        {scores.map((s) => (
                          <option key={s.id} value={s.id}>
                            version {s.version}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  <NewScore model={model} />
                </div>
              </section>
              <ClassTable rows={m.classes} task={model.task} />
              {m.confusion && m.classes.length <= 30 && (
                <Confusion names={m.classes.map((c) => c.name)} table={m.confusion} />
              )}
              <Mistakes rows={mistakes} project={project} />
              <details className="text-sm">
                <summary className="text-soft">Technical details</summary>
                <dl className="mt-3 grid max-w-md grid-cols-2 gap-x-6 gap-y-1.5">
                  {[
                    ['Architecture', model.architecture],
                    [m.primary_name, m.primary.toFixed(3)],
                    ...(m.ap50_95 === undefined ? [] : [['mAP50-95', m.ap50_95.toFixed(3)]]),
                    ['Precision', m.precision.toFixed(3)],
                    ['Recall', m.recall.toFixed(3)],
                    ['F1', m.f1.toFixed(3)],
                    ['Threshold', m.threshold.toFixed(2)],
                    ['File size', bytes(model.size_bytes)],
                  ].map(([k, v]) => (
                    <div key={k} className="contents">
                      <dt className="text-soft">{k}</dt>
                      <dd className="tabular-nums">{v}</dd>
                    </div>
                  ))}
                </dl>
              </details>
            </>
          );
        }}
      </Loaded>
    </div>
  );
}

/** Offers to score an older model on the newest images. */
function NewScore({ model }: { model: Model }) {
  const { can } = useAuth();
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useJob(jobId).data;
  const versions = useQuery({
    queryKey: ['project', model.project_id, 'snapshots'],
    queryFn: () => get<Snapshot[]>(`/projects/${model.project_id}/snapshots`),
  });
  const newest = versions.data?.[0];
  const start = useChange(
    () => post<Job>(`/models/${model.id}/evaluate`, { snapshot_id: newest!.id }),
    [],
    (created) => setJobId(created.id),
  );
  const scored = model.scores.some((s) => s.snapshot_id === newest?.id && s.split === 'test');
  if (!can('developer') || !newest || scored) return null;
  const busy = start.isPending || isActive(job);
  return (
    <div className="mt-3 space-y-2">
      <Button busy={busy} onClick={() => start.mutate()}>
        {busy ? 'Scoring' : `Score on the newest images (version ${newest.number})`}
      </Button>
      <Problem error={start.error ?? (job?.status === 'failed' ? new Error(job.error) : null)} />
    </div>
  );
}

function ClassTable({ rows, task }: { rows: ClassScore[]; task: Project['task'] }) {
  const noun = task === 'classify' ? 'images' : 'objects';
  return (
    <section aria-labelledby="by-class">
      <h2 id="by-class" className="mb-3">
        By class
      </h2>
      <div className="overflow-x-auto rounded-lg border border-line bg-panel">
        <table className="table">
          <thead>
            <tr>
              <th scope="col">Class</th>
              <th scope="col">Found</th>
              <th scope="col">Missed</th>
              <th scope="col">Wrongly marked</th>
              <th scope="col">Finds</th>
              <th scope="col">Is right</th>
            </tr>
          </thead>
          <tbody className="tabular-nums">
            {rows.map((c) => (
              <tr key={c.name}>
                <th scope="row" className="!text-ink">
                  {c.name}
                </th>
                {c.labels || c.wrong ? (
                  <>
                    <td>{c.found}</td>
                    <td>{c.missed}</td>
                    <td>{c.wrong}</td>
                    <td>{c.labels ? percent(c.recall) : 'No labels'}</td>
                    <td>{c.found + c.wrong ? percent(c.precision) : 'Never marked'}</td>
                  </>
                ) : (
                  <td colSpan={5} className="text-soft">
                    There were no {noun} of this class to check
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Confusion({ names, table }: { names: string[]; table: number[][] }) {
  return (
    <section aria-labelledby="mixups">
      <h2 id="mixups" className="mb-1">
        What gets mixed up
      </h2>
      <p className="mb-3 text-sm text-soft">
        Each row is what an image really shows. Columns are what the model said.
      </p>
      <div className="overflow-x-auto">
        <table className="border-separate border-spacing-0.5 text-sm">
          <thead>
            <tr>
              <td />
              {names.map((n) => (
                <th
                  key={n}
                  scope="col"
                  className="max-w-28 truncate px-2 py-1 font-medium text-soft"
                >
                  {n}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.map((row, i) => {
              const total = row.reduce((a, b) => a + b, 0);
              return (
                <tr key={names[i]}>
                  <th
                    scope="row"
                    className="max-w-40 truncate px-2 text-right font-medium text-soft"
                  >
                    {names[i]}
                  </th>
                  {row.map((n, j) => (
                    <td
                      key={names[j]}
                      title={`${names[i]} called ${names[j]}: ${n}`}
                      className="h-10 min-w-14 rounded text-center tabular-nums"
                      style={{
                        // One hue, stronger for more. Capped so that the numbers stay readable.
                        backgroundColor: `color-mix(in srgb, #256abf ${total ? (n / total) * 90 : 0}%, #222a32)`,
                      }}
                    >
                      {n}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Mistakes({ rows, project }: { rows: Mistake[]; project: Project }) {
  const [open, setOpen] = useState<Mistake | null>(null);
  const classify = project.task === 'classify';
  return (
    <section aria-labelledby="mistakes">
      <h2 id="mistakes" className="mb-1">
        Where it goes wrong
      </h2>
      <p className="mb-3 text-sm text-soft">
        {rows.length
          ? 'The images with the most mistakes. Check their labels too: a wrong label counts as a mistake.'
          : 'No mistakes on the images it was checked with.'}
      </p>
      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">
        {rows.map((r) => (
          <li key={r.image_id}>
            <button
              type="button"
              onClick={() => setOpen(r)}
              className="block w-full overflow-hidden rounded-lg border border-line bg-panel text-left hover:border-field"
            >
              <img
                src={thumbUrl(r.image_id)}
                alt={`Mistakes in ${r.file}`}
                loading="lazy"
                className="aspect-square w-full bg-raised object-contain"
              />
              <span className="block p-2 text-xs">
                {classify
                  ? `${r.labels[0].class_name}, called ${r.predictions[0].class_name}`
                  : [
                      r.missed && `${r.missed} missed`,
                      r.errors - r.missed && `${r.errors - r.missed} wrongly marked`,
                    ]
                      .filter(Boolean)
                      .join(', ')}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {open && (
        <Dialog title={open.file} onClose={() => setOpen(null)}>
          <div className="space-y-4">
            <ShapesOnImage
              src={fileUrl(open.image_id)}
              alt={`${open.file} with the model's mistakes`}
              width={open.width}
              height={open.height}
              shapes={[
                ...open.labels
                  .filter((l) => !l.ok)
                  .map((l): DrawnShape => ({
                    shape: l,
                    color: MISSED,
                    dashed: true,
                    title: `Missed: ${l.class_name}`,
                  })),
                ...open.predictions.map((p): DrawnShape => ({
                  shape: p,
                  color: p.ok ? FOUND : WRONG,
                  title: `${p.ok ? 'Right' : 'Wrong'}: ${p.class_name}, ${percent(p.score)} sure`,
                })),
              ]}
            />
            {classify ? (
              <p className="text-sm">
                Labeled {open.labels[0].class_name}. The model said {open.predictions[0].class_name}
                , {percent(open.predictions[0].score)} sure.
              </p>
            ) : (
              <ul className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
                {(
                  [
                    [FOUND, 'Found', false],
                    [MISSED, 'Missed', true],
                    [WRONG, 'Wrongly marked', false],
                  ] as const
                ).map(([color, name, dashed]) => (
                  <li key={name} className="flex items-center gap-2">
                    <span
                      className={`h-3 w-5 border-2 ${dashed ? 'border-dashed' : ''}`}
                      style={{ borderColor: color }}
                    />
                    {name}
                  </li>
                ))}
              </ul>
            )}
            <a className="link text-sm" href={`/projects/${project.id}/label/${open.image_id}`}>
              Check the labels of this image
            </a>
          </div>
        </Dialog>
      )}
    </section>
  );
}

function ModelActions({ model }: { model: Model }) {
  const { can } = useAuth();
  const navigate = useNavigate();
  const [dialog, setDialog] = useState<'try' | 'edit' | 'delete' | 'download' | null>(null);
  const [name, setName] = useState(model.name);
  const [threshold, setThreshold] = useState(model.threshold);
  const refresh = [['project']];
  const close = () => setDialog(null);
  const save = useChange(
    () =>
      patch(`/models/${model.id}`, {
        name,
        ...(model.task === 'classify' ? {} : { threshold }),
      }),
    refresh,
    close,
  );
  const remove = useChange(
    () => del(`/models/${model.id}`),
    refresh,
    () => void navigate(`/projects/${model.project_id}/results`),
  );
  return (
    <div className="flex flex-wrap gap-2">
      {can('annotator') && (
        <Button onClick={() => setDialog('try')}>
          <Upload size={16} aria-hidden /> Try it on an image
        </Button>
      )}
      {can('developer') && (
        <>
          <Button onClick={() => setDialog('download')}>
            <Download size={16} aria-hidden /> Download
          </Button>
          <Button onClick={() => setDialog('edit')}>Edit</Button>
          <Button onClick={() => setDialog('delete')}>Delete</Button>
        </>
      )}
      {dialog === 'try' && <TryIt model={model} onClose={close} />}
      {dialog === 'download' && (
        <Dialog title={`Download ${model.name}`} onClose={close}>
          <div className="space-y-5">
            <div className="space-y-2">
              <DownloadLink href={`/api/models/${model.id}/download/onnx`}>
                <Download size={16} aria-hidden /> ONNX, {bytes(model.size_bytes)}
              </DownloadLink>
              <p className="text-sm text-soft">
                For using the model in your own software. Runs almost anywhere, and contains its
                class names and settings.
              </p>
            </div>
            <div className="space-y-2">
              <DownloadLink href={`/api/models/${model.id}/download/pt`}>
                <Download size={16} aria-hidden /> PyTorch weights
              </DownloadLink>
              <p className="text-sm text-soft">For continuing to train it with Python.</p>
            </div>
          </div>
        </Dialog>
      )}
      {dialog === 'edit' && (
        <Dialog title="Edit model" onClose={close}>
          <form
            className="space-y-5"
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate();
            }}
          >
            <Field label="Name">
              {(p) => (
                <input
                  {...p}
                  className="input"
                  required
                  maxLength={200}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              )}
            </Field>
            {model.task !== 'classify' && (
              <Field
                label={`Only show what it is at least ${percent(threshold)} sure about`}
                help="Higher means fewer mistakes, but more things missed. This applies to new suggestions and predictions."
              >
                {(p) => (
                  <input
                    {...p}
                    type="range"
                    min={0.05}
                    max={0.95}
                    step={0.01}
                    className="w-full accent-accent"
                    value={threshold}
                    onChange={(e) => setThreshold(Number(e.target.value))}
                  />
                )}
              </Field>
            )}
            <Problem error={save.error} />
            <div className="flex justify-end gap-2">
              <Button onClick={close}>Cancel</Button>
              <Button type="submit" look="primary" busy={save.isPending}>
                Save
              </Button>
            </div>
          </form>
        </Dialog>
      )}
      {dialog === 'delete' && (
        <Confirm
          title={`Delete ${model.name}?`}
          action="Delete"
          busy={remove.isPending}
          error={remove.error}
          onConfirm={() => remove.mutate()}
          onClose={close}
        >
          The model, its scores and its files are removed. Images and labels stay.
        </Confirm>
      )}
    </div>
  );
}

function TryIt({ model, onClose }: { model: Model; onClose: () => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [shown, setShown] = useState<{ url: string; width: number; height: number } | null>(null);
  const [items, setItems] = useState<NamedItem[] | null>(null);
  const run = useChange(async (file: File) => {
    setItems(null);
    const url = URL.createObjectURL(file);
    const picture = new Image();
    picture.src = url;
    await picture.decode().catch(() => {
      throw new Error('This file is not an image your browser can show.');
    });
    setShown((old) => {
      if (old) URL.revokeObjectURL(old.url);
      return { url, width: picture.naturalWidth, height: picture.naturalHeight };
    });
    const job = await upload<Job>(`/models/${model.id}/predict`, file);
    setItems(await prediction(job.id));
  }, []);
  return (
    <Dialog title={`Try ${model.name}`} onClose={onClose}>
      <div className="space-y-4">
        <input
          ref={input}
          type="file"
          accept="image/jpeg,image/png,image/webp"
          aria-label="Image to try"
          className="sr-only"
          tabIndex={-1}
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) run.mutate(file);
            e.target.value = '';
          }}
        />
        <Button look="primary" busy={run.isPending} onClick={() => input.current?.click()}>
          {shown ? 'Choose another image' : 'Choose an image'}
        </Button>
        <Problem error={run.error} />
        {shown && (
          <ShapesOnImage
            src={shown.url}
            alt="Your image with what the model found"
            width={shown.width}
            height={shown.height}
            shapes={(items ?? []).map((i) => ({
              shape: i,
              color: '#f5b942',
              title: `${i.class_name}, ${percent(i.score)} sure`,
            }))}
          />
        )}
        {run.isPending && <Loading />}
        {items && (
          <div role="status">
            {items.length === 0 ? (
              <p>It found nothing in this image.</p>
            ) : (
              <ul className="flex flex-wrap gap-2">
                {items.map((i, n) => (
                  <li key={n}>
                    <Badge tone={n === 0 && model.task === 'classify' ? 'good' : 'plain'}>
                      {i.class_name} {percent(i.score)}
                    </Badge>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </Dialog>
  );
}
