import { usePromise } from "@raycast/utils";
import { useMemo, useRef } from "react";
import type { ManagedEntry } from "./lib/managed.ts";
import { getClient, statusExcludeTypes } from "./runtime.ts";

/** Managed entries indexed by absolute target path (for tags and encrypted detection). Failures stay silent. */
export function useManagedIndex() {
  const abortable = useRef<AbortController | null>(null);
  const { data } = usePromise(async () => (await getClient()).managed(abortable.current?.signal), [], {
    abortable,
    onError: () => undefined,
  });
  return useMemo(() => new Map<string, ManagedEntry>((data ?? []).map((entry) => [entry.target, entry])), [data]);
}

export function useStatus() {
  const abortable = useRef<AbortController | null>(null);
  return usePromise(async () => (await getClient()).status(statusExcludeTypes(), abortable.current?.signal), [], {
    abortable,
    failureToastOptions: { title: "Could not read chezmoi status" },
  });
}
