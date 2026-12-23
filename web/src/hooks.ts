import { useCallback, useEffect, useState } from "react";

import { ApiError } from "./api";

export type AsyncState<T> =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ready"; data: T };

export function messageOf(error: unknown): string {
  if (error instanceof ApiError) {
    return error.message;
  }
  return "Something went wrong. Retry, or check the server logs.";
}

/** Loads data whenever `deps` change. `reload` runs the load again with the same inputs. */
export function useAsync<T>(
  load: () => Promise<T>,
  deps: readonly unknown[],
): [AsyncState<T>, () => void] {
  const [state, setState] = useState<AsyncState<T>>({ status: "loading" });
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let active = true;
    setState({ status: "loading" });
    load()
      .then((data) => {
        if (active) {
          setState({ status: "ready", data });
        }
      })
      .catch((error: unknown) => {
        if (active) {
          setState({ status: "error", message: messageOf(error) });
        }
      });
    return () => {
      active = false;
    };
    // The caller lists every input the load depends on in `deps`.
  }, [...deps, version]);

  const reload = useCallback(() => setVersion((value) => value + 1), []);
  return [state, reload];
}
