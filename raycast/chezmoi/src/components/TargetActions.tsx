import { Action, ActionPanel, Alert, confirmAlert, Icon, useNavigation, Keyboard } from "@raycast/api";
import { showFailureToast } from "@raycast/utils";
import { buildApplyArgs } from "../lib/chezmoi.ts";
import type { ManagedEntry } from "../lib/managed.ts";
import type { StatusEntry } from "../lib/status.ts";
import { applyExcludeScripts, getClient, openSourceFile } from "../runtime.ts";
import { DiffView } from "./DiffView.tsx";
import { RunView } from "./RunView.tsx";
import { commandLine } from "../lib/format.ts";

interface Props {
  target: string;
  status?: StatusEntry;
  managed?: ManagedEntry;
  /** Hide "View Diff" when the diff is already on screen. */
  hideDiff?: boolean;
  onRefresh?: () => void;
}

/** Applies exactly one target, without --force: chezmoi refuses when the target changed since it was last written. */
export function useApplyTarget(onRefresh?: () => void) {
  const { push } = useNavigation();
  return async (target: string, status?: StatusEntry) => {
    const excludeScripts = applyExcludeScripts();
    const args = buildApplyArgs({ excludeScripts, target });
    const line = commandLine(["chezmoi", ...args]);
    const conflict = status?.section === "conflict";
    const confirmed = await confirmAlert({
      title: "Apply This Target?",
      message: `${target}\n\nRuns: ${line}${
        conflict
          ? "\n\nThis target was modified since chezmoi last wrote it. chezmoi will refuse to overwrite it and report why; nothing is forced."
          : ""
      }`,
      icon: Icon.Download,
      primaryAction: { title: "Apply", style: Alert.ActionStyle.Destructive },
    });
    if (!confirmed) return;
    try {
      const client = await getClient();
      push(
        <RunView
          spec={{
            title: "chezmoi apply",
            commandLine: line,
            start: (onData) => client.stream(args, onData),
            onFinish: () => onRefresh?.(),
          }}
        />,
      );
    } catch (error) {
      await showFailureToast(error, { title: "Could not start chezmoi" });
    }
  };
}

export function TargetActions({ target, status, managed, hideDiff, onRefresh }: Props) {
  const applyTarget = useApplyTarget(onRefresh);
  return (
    <>
      <ActionPanel.Section>
        {hideDiff ? null : (
          <Action.Push
            title="View Diff"
            icon={Icon.Eye}
            target={<DiffView target={target} encrypted={managed?.attributes.encrypted} />}
          />
        )}
        <Action
          title="Open Source File in Editor"
          icon={Icon.Pencil}
          shortcut={Keyboard.Shortcut.Common.Open}
          onAction={async () => openSourceFile(await getClient(), target, managed?.source)}
        />
        <Action.ShowInFinder
          title="Reveal Target in Finder"
          path={target}
          shortcut={{ modifiers: ["cmd", "shift"], key: "f" }}
        />
      </ActionPanel.Section>
      <ActionPanel.Section>
        {!status || status.applicable ? (
          <Action
            title="Apply This Target…"
            icon={Icon.Download}
            shortcut={{ modifiers: ["cmd", "shift"], key: "a" }}
            onAction={() => applyTarget(target, status)}
          />
        ) : null}
      </ActionPanel.Section>
      <ActionPanel.Section>
        <Action.CopyToClipboard
          title="Copy Target Path"
          content={target}
          shortcut={{ modifiers: ["cmd", "shift"], key: "," }}
        />
        {managed?.source ? <Action.CopyToClipboard title="Copy Source Path" content={managed.source} /> : null}
        {onRefresh ? (
          <Action
            title="Refresh"
            icon={Icon.ArrowClockwise}
            shortcut={Keyboard.Shortcut.Common.Refresh}
            onAction={onRefresh}
          />
        ) : null}
      </ActionPanel.Section>
    </>
  );
}
