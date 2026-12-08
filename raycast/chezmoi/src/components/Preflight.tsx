import { Action, ActionPanel, Alert, Color, confirmAlert, Icon, List, useNavigation, Keyboard } from "@raycast/api";
import { showFailureToast, usePromise } from "@raycast/utils";
import { useRef, useState } from "react";
import { buildApplyArgs, buildUpdateArgs } from "../lib/chezmoi.ts";
import { commandLine, plural, tildify } from "../lib/format.ts";
import { updateWarnings } from "../lib/git.ts";
import { countApplicable, groupBySection } from "../lib/status.ts";
import type { StatusEntry } from "../lib/status.ts";
import { useManagedIndex, useStatus } from "../hooks.ts";
import { applyExcludeScripts, commandsFilePath, getClient, HOME, loadCommandsFile, openInEditor } from "../runtime.ts";
import { CommandItem } from "./CustomCommands.tsx";
import { ErrorEmptyView } from "./ErrorView.tsx";
import { RunView } from "./RunView.tsx";
import { TargetActions } from "./TargetActions.tsx";

type Kind = "apply" | "update";

function BuiltinPreflight({ kind }: { kind: Kind }) {
  const { push } = useNavigation();
  const status = useStatus();
  const managed = useManagedIndex();
  const abortable = useRef<AbortController | null>(null);
  const tree = usePromise(
    async () => (kind === "update" ? (await getClient()).workingTree(abortable.current?.signal) : undefined),
    [],
    {
      abortable,
      onError: () => undefined,
    },
  );

  const entries = status.data ?? [];
  const pending = countApplicable(entries);
  const excludeScripts = applyExcludeScripts();
  const args = kind === "apply" ? buildApplyArgs({ excludeScripts }) : buildUpdateArgs({ excludeScripts });
  const line = commandLine(["chezmoi", ...args]);
  const verb = kind === "apply" ? "Apply" : "Update";
  const refresh = () => {
    status.revalidate();
    tree.revalidate();
  };
  const git = tree.data?.state;
  const warnings = git ? updateWarnings(git) : [];

  async function start() {
    const detail =
      kind === "apply"
        ? `${plural(pending, "target")} will change.`
        : `Pulls the working tree${git?.upstream ? ` from ${git.upstream}` : ""}, then applies.`;
    const confirmed = await confirmAlert({
      title: `${verb} Now?`,
      message: `${detail}\n\nRuns: ${line}\n\nNo --force: chezmoi's own prompts and pre-${kind} hooks apply, and a hook refusal is shown as is.${
        warnings.length ? `\n\n${warnings.join("\n")}` : ""
      }`,
      icon: kind === "apply" ? Icon.Download : Icon.ArrowDownCircle,
      primaryAction: { title: verb, style: Alert.ActionStyle.Destructive },
    });
    if (!confirmed) return;
    try {
      const client = await getClient();
      push(
        <RunView
          spec={{
            title: `chezmoi ${kind}`,
            commandLine: line,
            start: (onData) => client.stream(args, onData),
            onFinish: refresh,
          }}
        />,
      );
    } catch (error) {
      await showFailureToast(error, { title: "Could not start chezmoi" });
    }
  }

  const runAction = (
    <Action
      title={`${verb} All Changes…`}
      icon={kind === "apply" ? Icon.Download : Icon.ArrowDownCircle}
      shortcut={{ modifiers: ["cmd"], key: "return" }}
      onAction={start}
    />
  );
  const refreshAction = (
    <Action title="Refresh" icon={Icon.ArrowClockwise} shortcut={Keyboard.Shortcut.Common.Refresh} onAction={refresh} />
  );
  const canRun = !status.error && (kind === "update" || pending > 0);

  return (
    <List
      isLoading={status.isLoading || tree.isLoading}
      navigationTitle={verb}
      searchBarPlaceholder="Filter pending changes"
    >
      {status.error ? <ErrorEmptyView error={status.error} onRetry={refresh} /> : null}
      {!status.error && !status.isLoading && kind === "apply" && pending === 0 && entries.length === 0 ? (
        <List.EmptyView
          icon={Icon.CheckCircle}
          title="Nothing to Apply"
          description="Every target already matches its source."
          actions={<ActionPanel>{refreshAction}</ActionPanel>}
        />
      ) : null}
      {canRun ? (
        <List.Section title="Run">
          <List.Item
            title={kind === "apply" ? `Apply ${plural(pending, "Change")}` : "Update from Git and Apply"}
            subtitle={line}
            icon={{ source: kind === "apply" ? Icon.Download : Icon.ArrowDownCircle, tintColor: Color.Blue }}
            accessories={excludeScripts ? [{ tag: { value: "scripts excluded", color: Color.Orange } }] : []}
            actions={
              <ActionPanel>
                <Action title={`${verb}…`} icon={Icon.Play} onAction={start} />
                {refreshAction}
              </ActionPanel>
            }
          />
        </List.Section>
      ) : null}
      {kind === "update" ? (
        <List.Section title="Working Tree">
          {git ? (
            <>
              <List.Item
                title="Branch"
                icon={Icon.Switch}
                accessories={[
                  { text: git.detached ? "detached HEAD" : (git.branch ?? "unknown") },
                  git.upstream
                    ? {
                        tag: {
                          value: `↑${git.ahead} ↓${git.behind}`,
                          color: git.behind > 0 ? Color.Orange : Color.SecondaryText,
                        },
                        tooltip: `Ahead and behind ${git.upstream}`,
                      }
                    : { tag: { value: "no upstream", color: Color.Orange } },
                ]}
                actions={
                  <ActionPanel>
                    {runAction}
                    {refreshAction}
                  </ActionPanel>
                }
              />
              <List.Item
                title="Uncommitted Changes"
                icon={git.dirty + git.untracked > 0 ? Icon.Warning : Icon.CheckCircle}
                accessories={[
                  git.dirty + git.untracked === 0
                    ? { tag: { value: "clean", color: Color.Green } }
                    : { text: `${plural(git.dirty, "change")}${git.untracked ? `, ${git.untracked} untracked` : ""}` },
                ]}
                actions={
                  <ActionPanel>
                    {runAction}
                    {refreshAction}
                  </ActionPanel>
                }
              />
              {tree.data?.lastCommit ? (
                <List.Item
                  title="Last Commit"
                  icon={Icon.Tag}
                  accessories={[{ text: tree.data.lastCommit.subject }, { tag: tree.data.lastCommit.hash }]}
                  actions={
                    <ActionPanel>
                      {runAction}
                      {refreshAction}
                    </ActionPanel>
                  }
                />
              ) : null}
              {warnings.map((warning) => (
                <List.Item
                  key={warning}
                  title={warning}
                  icon={{ source: Icon.Warning, tintColor: Color.Orange }}
                  actions={
                    <ActionPanel>
                      {runAction}
                      {refreshAction}
                    </ActionPanel>
                  }
                />
              ))}
            </>
          ) : (
            <List.Item
              title={tree.isLoading ? "Reading working tree…" : "Working tree state unavailable"}
              subtitle={tree.isLoading ? undefined : "chezmoi git could not report on the source repository"}
              icon={Icon.Info}
              actions={<ActionPanel>{refreshAction}</ActionPanel>}
            />
          )}
        </List.Section>
      ) : null}
      {groupBySection(entries).map((group) => (
        <List.Section key={group.section} title={group.title} subtitle={String(group.entries.length)}>
          {group.entries.map((entry: StatusEntry) => (
            <List.Item
              key={entry.path}
              title={tildify(entry.path, HOME)}
              keywords={[entry.path, entry.label]}
              icon={entry.section === "conflict" ? { source: Icon.ExclamationMark, tintColor: Color.Orange } : Icon.Dot}
              accessories={[{ text: entry.label }, { tag: entry.code.replace(/ /g, "·") }]}
              actions={
                <ActionPanel>
                  <TargetActions
                    target={entry.path}
                    status={entry}
                    managed={managed.get(entry.path)}
                    onRefresh={refresh}
                  />
                  {canRun ? <ActionPanel.Section>{runAction}</ActionPanel.Section> : null}
                </ActionPanel>
              }
            />
          ))}
        </List.Section>
      ))}
    </List>
  );
}

/**
 * Apply and Update. A repository can redirect them to its own safer command through `overrides` in the custom
 * commands file; then chezmoi is never run directly from here.
 */
export function Preflight({ kind }: { kind: Kind }) {
  const file = usePromise(loadCommandsFile, []);
  const [useBuiltin, setUseBuiltin] = useState(false);

  if (file.isLoading || !file.data) return <List isLoading />;
  const data = file.data;

  if (data.state === "ok") {
    const id = data.config.overrides[kind];
    const command = id ? data.config.commands.find((c) => c.id === id) : undefined;
    if (command) {
      return (
        <List navigationTitle={kind === "apply" ? "Apply" : "Update"}>
          <List.Section
            title={`${kind === "apply" ? "Apply" : "Update"} Is Redirected`}
            subtitle={`overrides.${kind} in ${tildify(data.path, HOME)}`}
          >
            <CommandItem
              command={command}
              note={`replaces ${kind}`}
              extra={
                <Action
                  title="Reload File"
                  icon={Icon.ArrowClockwise}
                  shortcut={Keyboard.Shortcut.Common.Refresh}
                  onAction={file.revalidate}
                />
              }
            />
          </List.Section>
        </List>
      );
    }
  }

  if (data.state === "invalid" && !useBuiltin) {
    return (
      <List navigationTitle={kind === "apply" ? "Apply" : "Update"}>
        <List.Section title={`Problems in ${tildify(data.path, HOME)}`} subtitle="the file may redirect this command">
          {data.errors.map((message, index) => (
            <List.Item
              key={index}
              title={message}
              icon={Icon.XMarkCircle}
              actions={
                <ActionPanel>
                  <Action
                    title="Open Commands File in Editor"
                    icon={Icon.Pencil}
                    onAction={() => openInEditor(commandsFilePath())}
                  />
                  <Action
                    title={kind === "apply" ? "Use Regular Apply Anyway" : "Use Regular Update Anyway"}
                    icon={Icon.ArrowRight}
                    onAction={() => setUseBuiltin(true)}
                  />
                  <Action.CopyToClipboard title="Copy All Errors" content={data.errors.join("\n")} />
                  <Action
                    title="Reload File"
                    icon={Icon.ArrowClockwise}
                    shortcut={Keyboard.Shortcut.Common.Refresh}
                    onAction={file.revalidate}
                  />
                </ActionPanel>
              }
            />
          ))}
        </List.Section>
      </List>
    );
  }

  return <BuiltinPreflight kind={kind} />;
}
