import { Link } from 'react-router';
import { Empty, Loaded } from '../components/ui';
import { ago, percent, TASKS } from '../lib/format';
import { useModels } from '../lib/queries';

export function Models() {
  const models = useModels();
  return (
    <div className="space-y-6">
      <h1>Models</h1>
      <Loaded query={models}>
        {(rows) =>
          rows.length === 0 ? (
            <Empty title="No models yet">Models you train in a project are listed here.</Empty>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-line bg-panel">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col">Project</th>
                    <th scope="col">Does</th>
                    <th scope="col">Score</th>
                    <th scope="col">Trained</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((m) => {
                    const score = m.scores.find((s) => s.split === 'test');
                    return (
                      <tr key={m.id}>
                        <td>
                          <Link className="link" to={`/projects/${m.project_id}/results/${m.id}`}>
                            {m.name}
                          </Link>
                        </td>
                        <td>{m.project}</td>
                        <td>{TASKS[m.task].name}</td>
                        <td className="tabular-nums">{score ? percent(score.primary) : 'None'}</td>
                        <td>{ago(m.created_at)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )
        }
      </Loaded>
    </div>
  );
}
