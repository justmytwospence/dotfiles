import { Action, ActionPanel, Detail, Icon, Keyboard } from "@raycast/api";
import { usePromise } from "@raycast/utils";
import { useRef } from "react";
import { prepareDiff } from "../lib/diff.ts";
import type { PreparedDiff } from "../lib/diff.ts";
import { fence, tildify } from "../lib/format.ts";
import { diffExcludeTypes, diffSettings, getClient, HOME, openSourceFile } from "../runtime.ts";
import { errorText } from "./ErrorView.tsx";

async function loadDiff(target: string, encrypted: boolean | undefined, signal?: AbortSignal): Promise<PreparedDiff> {
  const settings = diffSettings(encrypted);
  // Decide before running chezmoi: hidden and encrypted targets are never even diffed.
  const early = prepareDiff("x", target, settings);
  if (early.kind === "hidden") return early;
  const client = await getClient();
  const raw = await client.diff(target, diffExcludeTypes(), signal);
  return prepareDiff(raw, target, settings);
}

/** Scoped diff of one target (`chezmoi diff --no-pager -- <target>`), redacted and filtered by the preferences. */
export function DiffView({ target, encrypted }: { target: string; encrypted?: boolean }) {
  const abortable = useRef<AbortController | null>(null);
  const { data, isLoading, error, revalidate } = usePromise(
    (path: string, isEncrypted: boolean | undefined) => loadDiff(path, isEncrypted, abortable.current?.signal),
    [target, encrypted],
    {
      abortable,
      failureToastOptions: { title: "Could not load the diff" },
    },
  );

  let markdown: string;
  if (error) {
    const { title, output } = errorText(error);
    markdown = `# Could Not Load the Diff\n\n${title}${output && output !== title ? `\n\n${fence(output)}` : ""}`;
  } else if (!data) {
    markdown = isLoading ? "_Loading diff…_" : "";
  } else if (data.kind === "hidden") {
    markdown = `# Diff Hidden\n\n${data.reason}`;
  } else if (data.kind === "empty") {
    markdown =
      "# No Differences\n\nThe target matches its source, or its type is excluded from diffs in the extension preferences.";
  } else {
    const notes: string[] = [];
    if (data.redactedLines > 0)
      notes.push(
        `${data.redactedLines} line${data.redactedLines === 1 ? "" : "s"} had secret-looking values replaced with •••.`,
      );
    if (data.truncated) notes.push("The diff is truncated.");
    markdown = `${notes.length ? `> ${notes.join(" ")}\n\n` : ""}${fence(data.text, "diff")}`;
  }

  const diffText = data?.kind === "diff" ? data.text : undefined;
  return (
    <Detail
      navigationTitle={tildify(target, HOME)}
      isLoading={isLoading}
      markdown={markdown}
      metadata={
        <Detail.Metadata>
          <Detail.Metadata.Label title="Target" text={tildify(target, HOME)} />
          <Detail.Metadata.Label title="Excluded Types" text={diffExcludeTypes().join(", ")} />
          {data?.kind === "diff" ? (
            <Detail.Metadata.Label title="Redacted Lines" text={String(data.redactedLines)} />
          ) : null}
        </Detail.Metadata>
      }
      actions={
        <ActionPanel>
          {diffText ? <Action.CopyToClipboard title="Copy Diff" content={diffText} /> : null}
          <Action
            title="Open Source File in Editor"
            icon={Icon.Pencil}
            shortcut={Keyboard.Shortcut.Common.Open}
            onAction={async () => openSourceFile(await getClient(), target)}
          />
          <Action.ShowInFinder
            title="Reveal Target in Finder"
            path={target}
            shortcut={{ modifiers: ["cmd", "shift"], key: "f" }}
          />
          <Action.CopyToClipboard
            title="Copy Target Path"
            content={target}
            shortcut={{ modifiers: ["cmd", "shift"], key: "," }}
          />
          <Action
            title="Refresh"
            icon={Icon.ArrowClockwise}
            shortcut={Keyboard.Shortcut.Common.Refresh}
            onAction={revalidate}
          />
        </ActionPanel>
      }
    />
  );
}
