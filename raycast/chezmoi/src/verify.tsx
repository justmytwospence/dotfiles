import { Icon, showToast, Toast } from "@raycast/api";
import { usePromise } from "@raycast/utils";
import { useRef } from "react";
import { StatusList } from "./components/StatusList.tsx";
import { useManagedIndex } from "./hooks.ts";
import { plural } from "./lib/format.ts";
import { getClient, verifyExcludeTypes } from "./runtime.ts";

async function runVerify(signal?: AbortSignal) {
  const client = await getClient();
  const exclude = verifyExcludeTypes();
  const verify = await client.verify(exclude, signal);
  if (verify.ok) {
    await showToast({ style: Toast.Style.Success, title: "All targets match", message: "chezmoi verify exited 0" });
    return { verify, entries: [] };
  }
  // verify only says "no"; status says which targets differ.
  const entries = await client.status(exclude, signal);
  await showToast({
    style: Toast.Style.Failure,
    title: "Verification failed",
    message:
      entries.length > 0 ? `${plural(entries.length, "target")} differ` : `exit code ${verify.exitCode ?? "unknown"}`,
  });
  return { verify, entries };
}

export default function Command() {
  const abortable = useRef<AbortController | null>(null);
  const { data, isLoading, error, revalidate } = usePromise(() => runVerify(abortable.current?.signal), [], {
    abortable,
    failureToastOptions: { title: "Could not run chezmoi verify" },
  });
  const managed = useManagedIndex();
  const failedWithoutEntries = data && !data.verify.ok && data.entries.length === 0;
  return (
    <StatusList
      navigationTitle="Verify"
      entries={data?.entries}
      managed={managed}
      isLoading={isLoading}
      error={error}
      onRefresh={revalidate}
      emptyIcon={failedWithoutEntries ? Icon.XMarkCircle : Icon.CheckCircle}
      emptyTitle={failedWithoutEntries ? `Verify Failed (exit ${data.verify.exitCode ?? "?"})` : "Everything Matches"}
      emptyDescription={
        failedWithoutEntries
          ? data.verify.output || "chezmoi verify failed without output."
          : "Every target matches its source."
      }
    />
  );
}
