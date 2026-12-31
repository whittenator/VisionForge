import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from './api';

const AUTOSAVE_MS = 700;

/** Saves changes shortly after they are made, one request at a time. */
export function useSaving<T>({
  revision: first,
  done: initiallyDone = false,
  value,
  version,
  readOnly,
  send: store,
}: {
  /** The state of the server's copy when the page was opened. */
  revision: number;
  done?: boolean;
  value: T;
  /** Goes up with every change. */
  version: number;
  readOnly: boolean;
  send: (
    value: T,
    revision: number,
    done: boolean,
  ) => Promise<{ revision: number; done?: boolean }>;
}) {
  const [error, setError] = useState<Error | null>(null);
  const [busy, setBusy] = useState<'auto' | 'done' | null>(null);
  const [done, setDone] = useState(initiallyDone);
  const [savedVersion, setSavedVersion] = useState(0);
  const revision = useRef(first);
  const chain = useRef<Promise<boolean>>(Promise.resolve(true));
  const latest = useRef({ value, version, saved: 0, done: initiallyDone, store });
  useEffect(() => {
    latest.current.value = value;
    latest.current.store = store;
    latest.current.version = version;
  });

  const send = useCallback(async (finish?: boolean): Promise<boolean> => {
    const now = latest.current;
    if (!finish && now.version === now.saved) return true;
    const sent = now.version;
    setBusy(finish ? 'done' : 'auto');
    try {
      // Changing a finished image keeps it finished.
      const saved = await now.store(now.value, revision.current, finish || now.done);
      revision.current = saved.revision;
      latest.current.saved = sent;
      latest.current.done = saved.done ?? false;
      setDone(saved.done ?? false);
      setSavedVersion(sent);
      setError(null);
      return true;
    } catch (e) {
      setError(e instanceof Error ? e : new Error('Could not save.'));
      return false;
    } finally {
      setBusy(null);
    }
  }, []);
  const save = useCallback(
    (finish?: boolean) => {
      chain.current = chain.current.then(() => send(finish));
      return chain.current;
    },
    [send],
  );

  const conflict = error instanceof ApiError && error.status === 409;
  useEffect(() => {
    if (readOnly || conflict || version === savedVersion) return;
    const timer = setTimeout(() => void save(), AUTOSAVE_MS);
    return () => clearTimeout(timer);
  }, [version, savedVersion, save, readOnly, conflict]);

  // Leaving the page must not lose the last change.
  useEffect(() => {
    if (readOnly) return;
    const warn = (e: BeforeUnloadEvent) => {
      if (latest.current.version !== latest.current.saved) {
        void save();
        e.preventDefault();
      }
    };
    window.addEventListener('beforeunload', warn);
    return () => {
      window.removeEventListener('beforeunload', warn);
      void save();
    };
  }, [save, readOnly]);

  const text = error ? 'Not saved' : busy ? 'Saving' : version === savedVersion ? 'Saved' : '';
  const flush = () => (readOnly ? Promise.resolve(true) : save());
  return { save, flush, error, conflict, busy, done, text };
}
