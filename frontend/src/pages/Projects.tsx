import { useQuery } from '@tanstack/react-query';
import { ImageIcon, Plus } from 'lucide-react';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router';
import {
  Badge,
  Button,
  Choices,
  Dialog,
  Empty,
  Field,
  Loaded,
  Problem,
  Progress,
} from '../components/ui';
import { get, post, thumbUrl } from '../lib/api';
import { useAuth } from '../lib/auth';
import { plural, TASKS } from '../lib/format';
import { useChange } from '../lib/queries';
import type { Project, Task } from '../lib/types';

export function Projects() {
  const { can } = useAuth();
  const [creating, setCreating] = useState(false);
  const projects = useQuery({
    queryKey: ['projects'],
    queryFn: () => get<Project[]>('/projects'),
  });
  const create = can('developer') && (
    <Button look="primary" onClick={() => setCreating(true)}>
      <Plus size={16} aria-hidden /> New project
    </Button>
  );
  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-4">
        <h1>Projects</h1>
        {!!projects.data?.length && create}
      </div>
      <Loaded query={projects}>
        {(rows) =>
          rows.length === 0 ? (
            <Empty title="Teach a model to see">
              <p>
                {can('developer')
                  ? 'Create a project, add images, label some of them, and train a model.'
                  : 'There are no projects yet.'}
              </p>
              {create}
            </Empty>
          ) : (
            <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {rows.map((p) => (
                <li key={p.id}>
                  <Link
                    to={`/projects/${p.id}`}
                    className="block overflow-hidden rounded-lg border border-line bg-panel hover:border-field"
                  >
                    <div className="flex h-36 items-center justify-center bg-raised">
                      {p.cover_id ? (
                        <img
                          src={thumbUrl(p.cover_id)}
                          alt=""
                          loading="lazy"
                          className="h-full w-full object-cover"
                        />
                      ) : (
                        <ImageIcon size={32} className="text-field" aria-hidden />
                      )}
                    </div>
                    <div className="space-y-3 p-4">
                      <div className="flex items-start justify-between gap-2">
                        <h2 className="text-base break-words">{p.name}</h2>
                        <Badge>{TASKS[p.task].name}</Badge>
                      </div>
                      <Progress
                        value={p.images.total ? p.images.labeled / p.images.total : 0}
                        label={`${p.name}: images labeled`}
                      />
                      <p className="text-sm text-soft">
                        {p.images.labeled.toLocaleString()} of {plural(p.images.total, 'image')}{' '}
                        labeled
                      </p>
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          )
        }
      </Loaded>
      {creating && <NewProject onClose={() => setCreating(false)} />}
    </div>
  );
}

function NewProject({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const [name, setName] = useState('');
  const [task, setTask] = useState<Task>('detect');
  const [classes, setClasses] = useState('');
  const create = useChange(
    () =>
      post<Project>('/projects', {
        name,
        task,
        classes: classes
          .split(/[,\n]/)
          .map((c) => c.trim())
          .filter(Boolean),
      }),
    [['projects']],
    (project) => void navigate(`/projects/${project.id}`),
  );
  return (
    <Dialog title="New project" onClose={onClose}>
      <form
        className="space-y-5"
        onSubmit={(e) => {
          e.preventDefault();
          create.mutate();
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
        <Choices
          label="What should the model do?"
          value={task}
          onChange={setTask}
          options={(Object.keys(TASKS) as Task[]).map((value) => ({ value, ...TASKS[value] }))}
        />
        <Field
          label="Classes"
          help="The things to recognize, separated by commas. You can change them later."
        >
          {(p) => (
            <input
              {...p}
              className="input"
              placeholder="car, bicycle, person"
              value={classes}
              onChange={(e) => setClasses(e.target.value)}
            />
          )}
        </Field>
        <Problem error={create.error} />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" look="primary" busy={create.isPending}>
            Create project
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
