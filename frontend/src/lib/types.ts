export type Role = 'viewer' | 'annotator' | 'developer' | 'admin';
export type Task = 'detect' | 'segment' | 'classify';
export type Split = 'train' | 'val' | 'test';

export interface User {
  id: string;
  email: string;
  name: string;
  role: Role;
  is_active: boolean;
  last_login_at: string | null;
}

export interface LabelClass {
  id: string;
  name: string;
  color: string;
}

export interface Counts {
  total: number;
  unlabeled: number;
  in_progress: number;
  labeled: number;
}

export interface Project {
  id: string;
  name: string;
  description: string;
  task: Task;
  classes: LabelClass[];
  images: Counts;
  cover_id?: string | null;
}

export interface ProjectDetail extends Project {
  rejected: number;
  class_usage: Record<string, number>;
  min_labeled: number;
  next: {
    step: 'add' | 'classes' | 'label' | 'train' | 'training' | 'improve' | 'results';
    text: string;
    run_id?: string;
  };
}

export interface ImageRow {
  id: string;
  filename: string;
  width: number;
  height: number;
  status: 'unlabeled' | 'in_progress' | 'labeled';
  review: 'approved' | 'rejected' | null;
  review_note: string;
  split: Split | null;
}

export type Box = { x: number; y: number; w: number; h: number };
export type Polygon = { points: [number, number][] };
export type Point = { x: number; y: number };

export type Shape =
  | { type: 'box'; geometry: Box }
  | { type: 'polygon'; geometry: Polygon }
  | { type: 'point'; geometry: Point }
  | { type: 'tag'; geometry: Record<string, never> };

export type Label = Shape & {
  class_id: string;
  source: 'manual' | 'model' | 'import';
  /** The number of the object in its video section. */
  track?: number | null;
};
export type Item = Shape & { class_id: string; score: number };
export type NamedItem = Item & { class_name: string };

export interface ImageDetail extends ImageRow {
  project_id: string;
  revision: number;
  labeled_by: string | null;
  labels: Label[];
  suggestions: { model: string; items: Item[] } | null;
}

export interface Job {
  id: string;
  type: string;
  title: string;
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
  progress: number;
  message: string;
  error: string;
  result: Record<string, unknown> | null;
  project_id: string | null;
  cancel_requested: boolean;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  worker?: string | null;
}

export interface Snapshot {
  id: string;
  number: number;
  counts: { images: number; labels: number; splits: Record<Split, number> };
  created_at: string;
}

export interface HistoryRow {
  epoch: number;
  loss?: number;
  val_loss?: number;
  score?: number;
}

export interface Run {
  id: string;
  project_id: string;
  name: string;
  config: { size: string } & Record<string, unknown>;
  model_id: string | null;
  base_model_id: string | null;
  created_at: string;
  history: HistoryRow[];
  job: Job;
  snapshot: Snapshot;
  worker?: string | null;
}

export interface Score {
  id: string;
  snapshot_id: string;
  split: Split;
  version: number;
  primary: number;
  primary_name: string;
  images: number;
}

export interface Model {
  id: string;
  project_id: string;
  project: string;
  name: string;
  task: Task;
  architecture: string;
  size_bytes: number;
  threshold: number;
  created_at: string;
  scores: Score[];
}

export interface ClassScore {
  name: string;
  labels: number;
  found: number;
  missed: number;
  wrong: number;
  precision: number;
  recall: number;
  f1: number;
}

export interface Mistake {
  image_id: string;
  file: string;
  width: number;
  height: number;
  errors: number;
  missed: number;
  labels: (Shape & { class_name: string; ok: boolean })[];
  predictions: (NamedItem & { ok: boolean })[];
}

export interface Evaluation {
  id: string;
  model_id: string;
  split: Split;
  metrics: {
    primary: number;
    primary_name: string;
    ap50_95?: number;
    images: number;
    labels: number;
    found: number;
    missed: number;
    wrong: number;
    precision: number;
    recall: number;
    f1: number;
    threshold: number;
    classes: ClassScore[];
    confusion?: number[][];
  };
  mistakes: Mistake[];
}

export interface Round {
  id: string;
  number: number;
  strategy: string;
  count: number;
  state: 'choosing' | 'labeling' | 'ready' | 'empty' | 'failed';
  finished: number;
  total: number;
  model: { id: string; name: string } | null;
  run_id: string | null;
  new_model_id: string | null;
  job: Job | null;
}

export interface Worker {
  id: string;
  name: string;
  is_local: boolean;
  enabled: boolean;
  online: boolean;
  version: string;
  last_seen_at: string | null;
  jobs: string[];
  hardware: {
    cpu?: string;
    cores?: number;
    memory?: number;
    gpus?: { name: string; memory: number }[];
    gpu_ready?: boolean;
  };
  telemetry: {
    cpu?: number;
    memory_used?: number;
    disk_used?: number;
    gpus?: { busy: number | null; memory_used: number }[];
  };
}

export interface SystemStatus {
  version: string;
  storage_ok: boolean;
  disk_used: number;
  last_backup: string | null;
  queued_jobs: number;
  workers_online: number;
  workers_total: number;
  alerts: string[];
}

export interface Video {
  id: string;
  project_id: string;
  filename: string;
  size_bytes: number;
  part_size: number;
  parts: number;
  received: number;
  info: {
    fps: number;
    duration: number;
    width: number;
    height: number;
    /** Seconds between the pictures of the overview. */
    interval: number;
    pictures: number;
  } | null;
  job: Job | null;
  created_at: string;
  sections?: number;
}

export interface Keyframe {
  frame: number;
  /** Nothing here means that the object is gone from this frame on. */
  box: Box | null;
  source: 'manual' | 'model';
}

export interface Track {
  number: number;
  class_id: string;
  keyframes: Keyframe[];
}

export interface Clip {
  id: string;
  project_id: string;
  video_id: string;
  start: number;
  end: number;
  fps: number;
  frames: number;
  revision: number;
  finished_revision: number | null;
  job: Job | null;
}

export interface ClipDetail extends Clip {
  filename: string;
  width: number;
  height: number;
  tracks: Track[];
  images: number;
  can_track: boolean;
}

export interface VideoRun {
  id: string;
  model: string;
  created_at: string;
  job: Job;
  summary: {
    objects: Record<string, number>;
    timeline: Record<string, number[]>;
    duration: number;
    fps: number;
  } | null;
}

export interface VideoDetail extends Video {
  clips: (Clip & { tracks: number })[];
  runs: VideoRun[];
}
