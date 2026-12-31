/**
 * Video uploads. They live outside of the pages, so they go on while people work elsewhere in the
 * app. The server remembers which parts it has, so an upload can also go on another day.
 */
import { useSyncExternalStore } from 'react';
import { ApiError, post, put } from './api';
import type { Video } from './types';

export const VIDEO = /\.(mp4|m4v|mov|mkv|webm|avi|mpe?g|ts|mts|m2ts|wmv|flv|3gp)$/i;
export const isVideo = (file: File) => file.type.startsWith('video/') || VIDEO.test(file.name);

const ATTEMPTS = 12;
const LONGEST_PAUSE = 30_000;

export interface Upload {
  project: string;
  name: string;
  /** Empty until the server knows about it. */
  video: string;
  done: number;
  error: string;
}

let uploads: readonly Upload[] = [];
const listeners = new Set<() => void>();

function publish(next: readonly Upload[]) {
  uploads = next;
  listeners.forEach((l) => l());
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};

export const useUploads = (project: string) =>
  useSyncExternalStore(subscribe, () => uploads).filter((u) => u.project === project);

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** Sends one part, and waits out interruptions. */
async function sendPart(video: Video, file: File): Promise<Video> {
  const start = video.received * video.part_size;
  const part = file.slice(start, start + video.part_size);
  for (let attempt = 1; ; attempt += 1) {
    try {
      return await put<Video>(`/videos/${video.id}/parts/${video.received}`, part);
    } catch (e) {
      const passing = e instanceof ApiError && (e.status === 0 || e.status >= 500);
      if (!passing || attempt === ATTEMPTS) throw e;
      await wait(Math.min(1000 * 2 ** attempt, LONGEST_PAUSE));
    }
  }
}

/** Send a video in the background. `changed` is called when the list of videos has. */
export async function sendVideo(project: string, file: File, changed: () => void): Promise<void> {
  const same = (u: Upload) => u.project === project && u.name === file.name;
  if (uploads.some((u) => same(u) && !u.error)) return;
  let mine: Upload = { project, name: file.name, video: '', done: 0, error: '' };
  const set = (change: Partial<Upload>) => {
    const next = { ...mine, ...change };
    publish(uploads.map((u) => (u === mine ? next : u)));
    mine = next;
  };
  publish([...uploads.filter((u) => !same(u)), mine]);
  try {
    let video = await post<Video>(`/projects/${project}/videos`, {
      filename: file.name,
      size: file.size,
    });
    set({ video: video.id, done: video.received / video.parts });
    changed();
    while (video.received < video.parts) {
      video = await sendPart(video, file);
      set({ done: video.received / video.parts });
    }
    publish(uploads.filter((u) => u !== mine));
  } catch (e) {
    set({ error: e instanceof Error ? e.message : 'The upload stopped.' });
  }
  changed();
}

export const dismiss = (upload: Upload) => publish(uploads.filter((u) => u !== upload));

window.addEventListener('beforeunload', (e) => {
  if (uploads.some((u) => !u.error)) e.preventDefault();
});
