import { Sparkles } from 'lucide-react';
import { useState } from 'react';
import { useNavigate } from 'react-router';
import { del, post } from '../lib/api';
import { useAuth } from '../lib/auth';
import { plural } from '../lib/format';
import { useChange, useModels, useRounds } from '../lib/queries';
import type { Project, Round, Run } from '../lib/types';
import { Badge, Button, Dialog, Field, LinkButton, Problem, Progress } from './ui';

const STATE = {
  choosing: { name: 'Choosing images', tone: 'warn' },
  labeling: { name: 'Waiting for labels', tone: 'warn' },
  ready: { name: 'Labeled', tone: 'good' },
  empty: { name: 'Nothing found', tone: 'plain' },
  failed: { name: 'Failed', tone: 'bad' },
} as const;

/** Rounds of labeling the images that help the model most. */
export function Rounds({ project, openOnly = false }: { project: Project; openOnly?: boolean }) {
  const { can } = useAuth();
  const [starting, setStarting] = useState(false);
  const rounds = useRounds(project.id);
  const all = rounds.data ?? [];
  const shown = openOnly
    ? all
        .filter(
          (r) =>
            ['choosing', 'labeling', 'failed'].includes(r.state) ||
            (r.state === 'ready' && !r.run_id),
        )
        .slice(0, 1)
    : all;
  const waiting = project.images.unlabeled > 0;
  if (openOnly && !shown.length) {
    if (!waiting || !can('developer') || project.images.total < 50) return null;
    return (
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-panel px-5 py-3 text-sm">
        <p>
          Not sure where to start? VisionForge can pick the images that are most useful to label.
        </p>
        <Button onClick={() => setStarting(true)}>
          <Sparkles size={16} aria-hidden /> Choose images for me
        </Button>
        {starting && <StartRound project={project} onClose={() => setStarting(false)} />}
      </div>
    );
  }
  return (
    <section aria-label="Improve this model" className="space-y-3">
      {!openOnly && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2>Improve this model</h2>
            <p className="mt-1 text-sm text-soft">
              VisionForge finds the unlabeled images the model is least sure about. Labeling those
              helps more than labeling at random.
            </p>
          </div>
          {can('developer') && (
            <Button look="primary" disabled={!waiting} onClick={() => setStarting(true)}>
              <Sparkles size={16} aria-hidden /> Choose images
            </Button>
          )}
        </div>
      )}
      {!openOnly && !waiting && (
        <p className="text-sm text-soft">
          Every image is labeled already. Add more images to continue.
        </p>
      )}
      <Problem error={rounds.error} />
      <ul className="space-y-3">
        {shown.map((r) => (
          <RoundRow key={r.id} round={r} project={project} />
        ))}
      </ul>
      {starting && <StartRound project={project} onClose={() => setStarting(false)} />}
    </section>
  );
}

function RoundRow({ round, project }: { round: Round; project: Project }) {
  const { can } = useAuth();
  const navigate = useNavigate();
  const base = `/projects/${project.id}`;
  const refresh = [['project', project.id]];
  const retrain = useChange(
    () =>
      post<Run>(`${base}/runs`, {
        base_model_id: round.model?.id ?? null,
        round_id: round.id,
      }),
    refresh,
    (run) => void navigate(`${base}/runs/${run.id}`),
  );
  const remove = useChange(() => del(`/rounds/${round.id}`), refresh);
  return (
    <li className="card flex flex-wrap items-center gap-x-6 gap-y-3 py-4">
      <div className="min-w-56 grow space-y-2">
        <p className="flex items-center gap-2 font-medium">
          Round {round.number}
          <Badge tone={round.run_id ? 'plain' : STATE[round.state].tone}>
            {round.run_id ? 'Trained' : STATE[round.state].name}
          </Badge>
        </p>
        {round.state === 'choosing' ? (
          <>
            <Progress value={round.job?.progress ?? 0} label="Images looked at" />
            <p className="text-sm text-soft">
              {round.job?.message || 'Waiting for a worker to look at the images'}
            </p>
          </>
        ) : round.state === 'failed' ? (
          <p className="text-sm text-bad">{round.job?.error || 'The job was stopped.'}</p>
        ) : (
          <>
            <Progress
              value={round.total ? round.finished / round.total : 0}
              label={`Round ${round.number}: images labeled`}
            />
            <p className="text-sm text-soft">
              {round.finished} of {plural(round.total, 'image')} labeled
              {round.model && `, chosen with ${round.model.name}`}
            </p>
          </>
        )}
        <Problem error={retrain.error ?? remove.error} />
      </div>
      <div className="flex flex-wrap gap-2">
        {round.state === 'labeling' && can('annotator') && (
          <LinkButton look="primary" to={`${base}/label?round=${round.id}`}>
            Label these images
          </LinkButton>
        )}
        {(round.state === 'ready' || round.state === 'labeling') &&
          !round.run_id &&
          can('developer') && (
            <Button
              look={round.state === 'ready' ? 'primary' : 'plain'}
              busy={retrain.isPending}
              disabled={round.finished === 0}
              onClick={() => retrain.mutate()}
            >
              {round.model ? 'Retrain and compare' : 'Train'}
            </Button>
          )}
        {round.new_model_id ? (
          <LinkButton to={`${base}/results/${round.new_model_id}`}>See the new model</LinkButton>
        ) : (
          round.run_id && <LinkButton to={`${base}/runs/${round.run_id}`}>See training</LinkButton>
        )}
        {(round.state === 'failed' || round.state === 'empty') && can('developer') && (
          <Button busy={remove.isPending} onClick={() => remove.mutate()}>
            Remove
          </Button>
        )}
      </div>
    </li>
  );
}

function StartRound({ project, onClose }: { project: Project; onClose: () => void }) {
  const models = useModels(project.id);
  const [count, setCount] = useState(Math.min(20, project.images.unlabeled));
  const [strategy, setStrategy] = useState('balanced');
  const [modelId, setModelId] = useState('');
  const model = models.data?.find((m) => m.id === modelId) ?? models.data?.[0];
  const start = useChange(
    () => post(`/projects/${project.id}/rounds`, { count, strategy, model_id: model?.id ?? null }),
    [['project', project.id]],
    onClose,
  );
  return (
    <Dialog title="Choose images to label" onClose={onClose}>
      <form
        className="space-y-5"
        onSubmit={(e) => {
          e.preventDefault();
          start.mutate();
        }}
      >
        <Field
          label="How many images?"
          help={`${plural(project.images.unlabeled, 'image is', 'images are')} not labeled yet.`}
        >
          {(p) => (
            <input
              {...p}
              type="number"
              min={1}
              max={1000}
              required
              className="input"
              value={count || ''}
              onChange={(e) => setCount(Number(e.target.value))}
            />
          )}
        </Field>
        {model ? (
          <details className="space-y-4 text-sm">
            <summary className="text-soft">More options</summary>
            <Field label="Model">
              {(p) => (
                <select
                  {...p}
                  className="input"
                  value={model.id}
                  onChange={(e) => setModelId(e.target.value)}
                >
                  {models.data!.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            <Field label="How to choose">
              {(p) => (
                <select
                  {...p}
                  className="input"
                  value={strategy}
                  onChange={(e) => setStrategy(e.target.value)}
                >
                  <option value="balanced">Unsure and varied (recommended)</option>
                  <option value="uncertain">Only the ones the model is least sure about</option>
                  <option value="diverse">Only as varied as possible</option>
                </select>
              )}
            </Field>
          </details>
        ) : (
          <p className="text-sm text-soft">
            There is no model yet, so this picks images that look as different as possible.
          </p>
        )}
        <Problem error={start.error} />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" look="primary" busy={start.isPending || models.isPending}>
            Choose images
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
