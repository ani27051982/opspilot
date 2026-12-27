// Author: Animesh Kumar Dubey
import { useCallback, useEffect, useRef, useState } from "react";
import { get } from "./api";

export type Live<T> = { data?: T; error?: string; reload: () => Promise<void> };

/** Loads and keeps loading. After an error the last data stays on the screen, with a note beside it. */
export function useLive<T>(path: string | null, seconds = 10): Live<T> {
  const [state, setState] = useState<{ path: string | null; data?: T; error?: string }>({ path });
  const current = useRef(path);
  current.current = path;
  const asked = useRef(0);
  const shown = useRef(0);

  const reload = useCallback(async () => {
    if (path === null) return;
    const turn = ++asked.current;
    let next: { data?: T; error?: string };
    try {
      next = { data: await get<T>(path), error: undefined };
    } catch (error) {
      next = { error: (error as Error).message };
    }
    // An answer for a page that was left does not belong on the new one, and a slow answer to an older
    // question must not replace a newer one.
    if (current.current !== path || turn < shown.current) return;
    shown.current = turn;
    setState((old) => ({ data: old.path === path ? old.data : undefined, path, ...next }));
  }, [path]);

  useEffect(() => {
    void reload();
    const timer = setInterval(() => void reload(), seconds * 1000);
    return () => clearInterval(timer);
  }, [reload, seconds]);

  return { data: state.path === path ? state.data : undefined, error: state.path === path ? state.error : undefined, reload };
}

/** One change at a time: the button waits, and a refusal is shown in the words of the service. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const run = async (work: () => Promise<unknown>) => {
    setBusy(true);
    setError(undefined);
    try {
      await work();
    } catch (failed) {
      setError((failed as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run };
}
