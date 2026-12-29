import { useQuery, keepPreviousData } from '@tanstack/react-query';
import { Check, ChevronLeft, ChevronRight, ImagePlus, Pencil, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { Rounds } from '../components/Rounds';
import { Badge, Button, Confirm, Dialog, Empty, Field, Loaded, Problem } from '../components/ui';
import { get, post, thumbUrl } from '../lib/api';
import { useAuth } from '../lib/auth';
import { plural } from '../lib/format';
import { useChange } from '../lib/queries';
import type { ImageRow } from '../lib/types';
import { useShared } from './ProjectLayout';

const STATUS = {
  unlabeled: { name: 'Not labeled', tone: 'plain' },
  in_progress: { name: 'In progress', tone: 'warn' },
  labeled: { name: 'Done', tone: 'good' },
} as const;
const SPLIT = { train: 'Training', val: 'Checking', test: 'Scoring' };

type Change = { review?: 'approved' | 'rejected'; review_note?: string; split?: string };

export function Images() {
  const { project, addData } = useShared();
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [dialog, setDialog] = useState<'delete' | 'reject' | null>(null);
  const [note, setNote] = useState('');
  const page = Number(params.get('page') ?? 1);
  const editing = can('developer');

  const images = useQuery({
    queryKey: ['project', project.id, 'images', params.toString()],
    queryFn: () =>
      get<{ items: ImageRow[]; total: number; page_size: number }>(
        `/projects/${project.id}/images?${params}`,
      ),
    placeholderData: keepPreviousData,
  });
  const filter = (name: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value);
    else next.delete(name);
    if (name !== 'page') next.delete('page');
    setParams(next, { replace: name === 'search' });
    setPicked(new Set());
  };
  const refresh = [['project', project.id], ['projects']];
  const finish = () => {
    setPicked(new Set());
    setDialog(null);
    setNote('');
  };
  const update = useChange(
    (change: Change) =>
      post(`/projects/${project.id}/images/update`, { image_ids: [...picked], ...change }),
    refresh,
    finish,
  );
  const remove = useChange(
    () => post(`/projects/${project.id}/images/delete`, { image_ids: [...picked] }),
    refresh,
    finish,
  );
  const toggle = (id: string) => {
    const next = new Set(picked);
    if (!next.delete(id)) next.add(id);
    setPicked(next);
  };
  const filtered = ['status', 'review', 'class_id', 'split', 'round_id', 'search'].some((k) =>
    params.has(k),
  );

  if (project.images.total === 0) {
    return (
      <Empty title="No images yet">
        <p>
          Add photos or videos from your computer, or a zip file with images you have already
          labeled.
        </p>
        {editing && (
          <Button look="primary" onClick={addData}>
            <ImagePlus size={16} aria-hidden /> Add images
          </Button>
        )}
      </Empty>
    );
  }
  return (
    <div className="space-y-5">
      <Rounds project={project} openOnly />
      <div className="flex flex-wrap items-end gap-3">
        <Select label="Status" value={params.get('status')} onChange={(v) => filter('status', v)}>
          <option value="">All images ({project.images.total})</option>
          <option value="unlabeled">Not labeled ({project.images.unlabeled})</option>
          <option value="in_progress">In progress ({project.images.in_progress})</option>
          <option value="labeled">Done ({project.images.labeled})</option>
        </Select>
        <Select label="Review" value={params.get('review')} onChange={(v) => filter('review', v)}>
          <option value="">Any</option>
          <option value="none">Waiting for review</option>
          <option value="approved">Approved</option>
          <option value="rejected">Sent back ({project.rejected})</option>
        </Select>
        <Select
          label="Class"
          value={params.get('class_id')}
          onChange={(v) => filter('class_id', v)}
        >
          <option value="">Any</option>
          {project.classes.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </Select>
        <Select label="Used for" value={params.get('split')} onChange={(v) => filter('split', v)}>
          <option value="">Anything</option>
          <option value="train">Training</option>
          <option value="val">Checking</option>
          <option value="test">Scoring</option>
        </Select>
        <Search value={params.get('search') ?? ''} onChange={(v) => filter('search', v)} />
        {editing && (
          <Button className="ml-auto" onClick={addData}>
            <ImagePlus size={16} aria-hidden /> Add images
          </Button>
        )}
      </div>
      {params.has('round_id') && (
        <Badge>
          Images from one round
          <button type="button" aria-label="Show all images" onClick={() => filter('round_id', '')}>
            <X size={12} aria-hidden />
          </button>
        </Badge>
      )}

      {picked.size > 0 && (
        <div
          role="region"
          aria-label="Selected images"
          className="sticky top-0 z-10 flex flex-wrap items-center gap-2 rounded-lg border border-accent/50 bg-panel px-4 py-3"
        >
          <span className="mr-2 text-sm">{plural(picked.size, 'image')} selected</span>
          <Button busy={update.isPending} onClick={() => update.mutate({ review: 'approved' })}>
            Approve
          </Button>
          <Button onClick={() => setDialog('reject')}>Send back</Button>
          <label className="flex items-center gap-2 text-sm">
            Use for
            <select
              className="input w-auto"
              value=""
              onChange={(e) => update.mutate({ split: e.target.value })}
            >
              <option value="" disabled>
                Choose
              </option>
              {Object.entries(SPLIT).map(([value, name]) => (
                <option key={value} value={value}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <Button look="danger" onClick={() => setDialog('delete')}>
            Delete
          </Button>
          <Button look="quiet" className="ml-auto" onClick={() => setPicked(new Set())}>
            Clear selection
          </Button>
        </div>
      )}
      <Problem error={update.error} />

      <Loaded query={images}>
        {({ items, total, page_size }) =>
          total === 0 ? (
            <Empty title="No images match">
              {filtered && <Button onClick={() => setParams({})}>Show all images</Button>}
            </Empty>
          ) : (
            <>
              {editing && (
                <Button
                  look="quiet"
                  onClick={() =>
                    setPicked(
                      picked.size === items.length ? new Set() : new Set(items.map((i) => i.id)),
                    )
                  }
                >
                  {picked.size === items.length ? 'Select none' : 'Select all on this page'}
                </Button>
              )}
              <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
                {items.map((i) => (
                  <li key={i.id} className="group relative">
                    <Link
                      to={`/projects/${project.id}/label/${i.id}`}
                      className={`block overflow-hidden rounded-lg border bg-panel ${picked.has(i.id) ? 'border-accent' : 'border-line hover:border-field'}`}
                    >
                      <img
                        src={thumbUrl(i.id)}
                        alt=""
                        loading="lazy"
                        className="aspect-square w-full bg-raised object-contain"
                      />
                      <div className="space-y-1.5 p-2">
                        <p className="truncate text-xs" title={i.filename}>
                          {i.filename}
                        </p>
                        <div className="flex flex-wrap gap-1">
                          <Badge tone={STATUS[i.status].tone}>{STATUS[i.status].name}</Badge>
                          {i.review === 'approved' && (
                            <Badge tone="good">
                              <Check size={11} aria-hidden /> Approved
                            </Badge>
                          )}
                          {i.review === 'rejected' && (
                            <Badge tone="bad">
                              <Pencil size={11} aria-hidden /> Sent back
                            </Badge>
                          )}
                        </div>
                      </div>
                    </Link>
                    {editing && (
                      <input
                        type="checkbox"
                        aria-label={`Select ${i.filename}`}
                        checked={picked.has(i.id)}
                        onChange={() => toggle(i.id)}
                        className="absolute top-2 left-2 size-5 accent-accent"
                      />
                    )}
                  </li>
                ))}
              </ul>
              {total > page_size && (
                <nav aria-label="Pages" className="flex items-center justify-center gap-4">
                  <Button disabled={page <= 1} onClick={() => filter('page', String(page - 1))}>
                    <ChevronLeft size={16} aria-hidden /> Previous
                  </Button>
                  <span className="text-sm text-soft">
                    Page {page} of {Math.ceil(total / page_size)}
                  </span>
                  <Button
                    disabled={page * page_size >= total}
                    onClick={() => filter('page', String(page + 1))}
                  >
                    Next <ChevronRight size={16} aria-hidden />
                  </Button>
                </nav>
              )}
            </>
          )
        }
      </Loaded>

      {dialog === 'delete' && (
        <Confirm
          title={`Delete ${plural(picked.size, 'image')}?`}
          action="Delete"
          busy={remove.isPending}
          error={remove.error}
          onConfirm={() => remove.mutate()}
          onClose={() => setDialog(null)}
        >
          The images and their labels are removed. Models you have already trained keep working.
        </Confirm>
      )}
      {dialog === 'reject' && (
        <Dialog title="Send back for changes" onClose={() => setDialog(null)}>
          <form
            className="space-y-5"
            onSubmit={(e) => {
              e.preventDefault();
              update.mutate({ review: 'rejected', review_note: note });
            }}
          >
            <Field
              label="What should change?"
              help="Shown to whoever labels the image next. Only finished images are sent back."
            >
              {(p) => (
                <textarea
                  {...p}
                  className="input"
                  rows={3}
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                />
              )}
            </Field>
            <div className="flex justify-end gap-2">
              <Button onClick={() => setDialog(null)}>Cancel</Button>
              <Button type="submit" look="primary" busy={update.isPending}>
                Send back
              </Button>
            </div>
          </form>
        </Dialog>
      )}
    </div>
  );
}

function Select({
  label,
  value,
  onChange,
  children,
}: {
  label: string;
  value: string | null;
  onChange: (value: string) => void;
  children: React.ReactNode;
}) {
  return (
    <Field label={label}>
      {(p) => (
        <select
          {...p}
          className="input w-auto max-w-52"
          value={value ?? ''}
          onChange={(e) => onChange(e.target.value)}
        >
          {children}
        </select>
      )}
    </Field>
  );
}

function Search({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const [text, setText] = useState(value);
  useEffect(() => {
    if (text === value) return;
    const timer = setTimeout(() => onChange(text), 300);
    return () => clearTimeout(timer);
  });
  return (
    <Field label="File name">
      {(p) => (
        <input
          {...p}
          type="search"
          className="input w-44"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      )}
    </Field>
  );
}
