import { ArrowRight, Settings } from 'lucide-react';
import { useState } from 'react';
import { NavLink, Outlet, useOutletContext, useParams } from 'react-router';
import { AddData } from '../components/AddData';
import { Button, LinkButton, Loaded } from '../components/ui';
import { useAuth } from '../lib/auth';
import { TASKS } from '../lib/format';
import { useProject } from '../lib/queries';
import type { ProjectDetail } from '../lib/types';

interface Shared {
  project: ProjectDetail;
  addData: () => void;
}
export const useShared = () => useOutletContext<Shared>();

export function ProjectLayout() {
  const { projectId = '' } = useParams();
  const query = useProject(projectId);
  const [adding, setAdding] = useState(false);
  return (
    <Loaded query={query}>
      {(project) => {
        const shared: Shared = { project, addData: () => setAdding(true) };
        const base = `/projects/${project.id}`;
        const tabs: [string, string][] = [
          ['', 'Images'],
          ['/videos', 'Videos'],
          ['/label', 'Label'],
          ['/train', 'Train'],
          ['/results', 'Results'],
        ];
        return (
          <div className="space-y-6">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <h1 className="break-words">{project.name}</h1>
                <p className="mt-1 text-sm text-soft">
                  {[TASKS[project.task].name, project.description].filter(Boolean).join('. ')}
                </p>
              </div>
              <NavLink
                to={`${base}/settings`}
                className="flex items-center gap-2 rounded-md p-2 text-sm text-soft hover:text-ink aria-[current=page]:text-accent"
              >
                <Settings size={16} aria-hidden /> Project settings
              </NavLink>
            </div>
            <NextStep {...shared} />
            <nav aria-label="Project" className="flex gap-1 overflow-x-auto border-b border-line">
              {tabs.map(([path, name]) => (
                <NavLink
                  key={path}
                  to={base + path}
                  end={path === ''}
                  className="border-b-2 border-transparent px-4 py-2 text-soft hover:text-ink aria-[current=page]:border-accent aria-[current=page]:text-ink"
                >
                  {name}
                </NavLink>
              ))}
            </nav>
            <Outlet context={shared} />
            {adding && <AddData project={project} onClose={() => setAdding(false)} />}
          </div>
        );
      }}
    </Loaded>
  );
}

/** The one thing worth doing next. */
function NextStep({ project, addData }: Shared) {
  const { can } = useAuth();
  const base = `/projects/${project.id}`;
  const { step, text, run_id } = project.next;
  const go = (to: string, label: string) => (
    <LinkButton look="primary" to={base + to}>
      {label} <ArrowRight size={16} aria-hidden />
    </LinkButton>
  );
  const actions = {
    add: can('developer') && (
      <Button look="primary" onClick={addData}>
        Add images
      </Button>
    ),
    classes: can('developer') && go('/settings', 'Add classes'),
    label: can('annotator') && go('/label', 'Start labeling'),
    train: can('developer') && go('/train', 'Train a model'),
    training: go(`/runs/${run_id}`, 'Watch training'),
    improve: go('/results', 'Go to results'),
    results: go('/results', 'Go to results'),
  };
  return (
    <section
      aria-label="Next step"
      className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-accent/40 bg-accent/5 px-5 py-4"
    >
      <p>
        <span className="mr-2 text-sm font-medium text-accent">Next step</span>
        {text}
      </p>
      {actions[step]}
    </section>
  );
}
