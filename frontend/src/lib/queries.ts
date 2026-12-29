import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { get } from './api';
import type { Job, Model, ProjectDetail, Round, Run, Video, VideoDetail, Worker } from './types';

export const isActive = (job?: Job | null) => job?.status === 'queued' || job?.status === 'running';

export const useProject = (id: string) =>
  useQuery({
    queryKey: ['project', id],
    queryFn: () => get<ProjectDetail>(`/projects/${id}`),
    refetchInterval: (q) => (q.state.data?.next.step === 'training' ? 3000 : 15_000),
  });

export const useRuns = (id: string) =>
  useQuery({
    queryKey: ['project', id, 'runs'],
    queryFn: () => get<Run[]>(`/projects/${id}/runs`),
    refetchInterval: (q) => (q.state.data?.some((r) => isActive(r.job)) ? 3000 : 30_000),
  });

export const useModels = (projectId?: string) =>
  useQuery({
    queryKey: ['project', projectId ?? 'all', 'models'],
    queryFn: () => get<Model[]>(`/models${projectId ? `?project_id=${projectId}` : ''}`),
    refetchInterval: 10_000,
  });

export const useRounds = (id: string) =>
  useQuery({
    queryKey: ['project', id, 'rounds'],
    queryFn: () => get<Round[]>(`/projects/${id}/rounds`),
    refetchInterval: (q) => (q.state.data?.some((r) => r.state === 'choosing') ? 2000 : 30_000),
  });

export const useWorkers = () =>
  useQuery({
    queryKey: ['workers'],
    queryFn: () => get<Worker[]>('/workers'),
    refetchInterval: 5000,
  });

export const useVideos = (projectId: string) =>
  useQuery({
    queryKey: ['project', projectId, 'videos'],
    queryFn: () => get<Video[]>(`/projects/${projectId}/videos`),
    refetchInterval: (q) => (q.state.data?.some((v) => isActive(v.job)) ? 2000 : 30_000),
  });

export const useVideo = (projectId: string, id: string) =>
  useQuery({
    queryKey: ['project', projectId, 'videos', id],
    queryFn: () => get<VideoDetail>(`/videos/${id}`),
    refetchInterval: (q) => {
      const v = q.state.data;
      const jobs = v ? [v.job, ...[...v.clips, ...v.runs].map((x) => x.job)] : [];
      return jobs.some(isActive) ? 1500 : 30_000;
    },
  });

/** Follow a job until it ends. */
export const useJob = (id: string | null) =>
  useQuery({
    queryKey: ['job', id],
    queryFn: () => get<Job>(`/jobs/${id}`),
    enabled: !!id,
    refetchInterval: (q) => (!q.state.data || isActive(q.state.data) ? 1000 : false),
  });

/** A change on the server, after which the named data is loaded again. */
export function useChange<In = void, Out = unknown>(
  action: (input: In) => Promise<Out>,
  refresh: unknown[][],
  onSuccess?: (result: Out, input: In) => void,
) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: action,
    onSuccess: async (result, input) => {
      onSuccess?.(result, input);
      await Promise.all(refresh.map((queryKey) => client.invalidateQueries({ queryKey })));
    },
  });
}
