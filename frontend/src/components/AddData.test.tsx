import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, it, vi } from 'vitest';
import type { Project } from '../lib/types';
import { AddData } from './AddData';

const project = { id: 'p', task: 'detect' } as Project;
const answers: Record<string, [number, unknown]> = {
  'good.png': [201, {}],
  'again.png': [409, { detail: 'Already here.' }],
  'broken.png': [422, { detail: 'This is not an image.' }],
};

beforeEach(() => {
  // jsdom has no modal dialogs.
  HTMLDialogElement.prototype.showModal = vi.fn();
  HTMLDialogElement.prototype.close = vi.fn();
  vi.stubGlobal(
    'fetch',
    vi.fn(async (_url: string, init: RequestInit) => {
      const file = (init.body as FormData).get('file') as File;
      const [status, body] = answers[file.name];
      return new Response(JSON.stringify(body), { status });
    }),
  );
});
afterEach(cleanup);

it('says what happened to every file', async () => {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <AddData project={project} onClose={() => {}} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const files = Object.keys(answers).map((n) => new File(['x'], n, { type: 'image/png' }));
  await userEvent.upload(screen.getByLabelText('Choose files'), files);
  await screen.findByText(/Added 1 image\. Skipped 1 duplicate\./);
  screen.getByText('broken.png: This is not an image.');
});
