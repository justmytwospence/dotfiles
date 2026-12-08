import { Action, ActionPanel, Color, Icon, LaunchType, launchCommand, List, Keyboard } from "@raycast/api";
import { usePromise } from "@raycast/utils";
import type { ReactNode } from "react";
import { useRef } from "react";
import { ErrorEmptyView } from "./components/ErrorView.tsx";
import { countByKind } from "./lib/managed.ts";
import { countApplicable } from "./lib/status.ts";
import { plural, tildify } from "./lib/format.ts";
import { getClient, HOME, openDirectoryInTerminal, openInEditor, statusExcludeTypes } from "./runtime.ts";

const COMMANDS = [
  { name: "status", title: "Show Status", icon: Icon.List },
  { name: "managed", title: "Browse Managed Files", icon: Icon.Folder },
  { name: "verify", title: "Verify Targets", icon: Icon.CheckCircle },
  { name: "doctor", title: "Run Doctor", icon: Icon.Heartbeat },
  { name: "apply", title: "Apply Changes", icon: Icon.Download },
  { name: "update", title: "Update from Git", icon: Icon.ArrowDownCircle },
  { name: "custom-commands", title: "Run Custom Commands", icon: Icon.Terminal },
];

function PathActions({ path }: { path: string }) {
  return (
    <ActionPanel.Section>
      <Action title="Open in Editor" icon={Icon.Pencil} onAction={() => openInEditor(path)} />
      <Action.ShowInFinder path={path} shortcut={{ modifiers: ["cmd", "shift"], key: "f" }} />
      <Action title="Open in Terminal" icon={Icon.Terminal} onAction={() => openDirectoryInTerminal(path)} />
      <Action.CopyToClipboard title="Copy Path" content={path} shortcut={{ modifiers: ["cmd", "shift"], key: "," }} />
    </ActionPanel.Section>
  );
}

export default function Command() {
  const abortable = useRef<AbortController | null>(null);
  const signal = () => abortable.current?.signal;
  const info = usePromise(async () => (await getClient()).info(signal()), [], { abortable, onError: () => undefined });
  const version = usePromise(async () => (await getClient()).version(signal()), [], { onError: () => undefined });
  const tree = usePromise(async () => (await getClient()).workingTree(signal()), [], { onError: () => undefined });
  const managed = usePromise(async () => (await getClient()).managed(signal()), [], { onError: () => undefined });
  const status = usePromise(async () => (await getClient()).status(statusExcludeTypes(), signal()), [], {
    onError: () => undefined,
  });

  const refresh = () => {
    for (const query of [info, version, tree, managed, status]) query.revalidate();
  };
  const isLoading = info.isLoading || version.isLoading || tree.isLoading || managed.isLoading || status.isLoading;
  // Without the binary nothing else can work: show one actionable error.
  const fatal = info.error ?? version.error;
  const counts = managed.data ? countByKind(managed.data) : undefined;
  const git = tree.data?.state;
  const commit = tree.data?.lastCommit;

  const refreshAction = (
    <ActionPanel.Section>
      <Action
        title="Refresh"
        icon={Icon.ArrowClockwise}
        shortcut={Keyboard.Shortcut.Common.Refresh}
        onAction={refresh}
      />
    </ActionPanel.Section>
  );
  const row = (
    key: string,
    title: string,
    icon: Icon,
    accessories: List.Item.Accessory[],
    extra?: ReactNode,
    subtitle?: string,
  ) => (
    <List.Item
      key={key}
      title={title}
      subtitle={subtitle}
      icon={icon}
      accessories={accessories}
      actions={
        <ActionPanel>
          {extra}
          {refreshAction}
        </ActionPanel>
      }
    />
  );

  const loading = [{ text: "Loading…" }];
  const unavailable = [{ text: "Unavailable" }];
  const sourceDir = info.data?.sourceDir;
  const workingTree = info.data?.workingTree;

  return (
    <List isLoading={isLoading} searchBarPlaceholder="Filter overview">
      {fatal ? <ErrorEmptyView error={fatal} onRetry={refresh} /> : null}
      {fatal ? null : (
        <>
          <List.Section title="Repository">
            {row(
              "source",
              "Source Directory",
              Icon.Folder,
              [{ text: sourceDir ? tildify(sourceDir, HOME) : info.isLoading ? "Loading…" : "Unknown" }],
              sourceDir ? <PathActions path={sourceDir} /> : undefined,
            )}
            {workingTree && workingTree !== sourceDir
              ? row(
                  "tree",
                  "Working Tree",
                  Icon.Folder,
                  [{ text: tildify(workingTree, HOME) }],
                  <PathActions path={workingTree} />,
                )
              : null}
            {row(
              "branch",
              "Branch",
              Icon.Switch,
              git
                ? [
                    { text: git.detached ? "detached HEAD" : (git.branch ?? "unknown") },
                    ...(git.upstream
                      ? [
                          {
                            tag: {
                              value: `↑${git.ahead} ↓${git.behind}`,
                              color: git.behind > 0 ? Color.Orange : Color.SecondaryText,
                            },
                            tooltip: `Ahead and behind ${git.upstream}`,
                          },
                          { text: git.upstream },
                        ]
                      : [{ tag: { value: "no upstream", color: Color.Orange } }]),
                  ]
                : tree.isLoading
                  ? loading
                  : [{ text: "Not a git working tree" }],
            )}
            {row(
              "dirty",
              "Working Tree Changes",
              git && git.dirty + git.untracked > 0 ? Icon.Warning : Icon.CheckCircle,
              git
                ? [
                    git.dirty + git.untracked === 0
                      ? { tag: { value: "clean", color: Color.Green } }
                      : {
                          text: `${plural(git.dirty, "change")}${git.untracked ? `, ${git.untracked} untracked` : ""}`,
                        },
                  ]
                : tree.isLoading
                  ? loading
                  : unavailable,
            )}
            {commit
              ? row(
                  "commit",
                  "Last Commit",
                  Icon.Tag,
                  [
                    { text: commit.subject },
                    { date: new Date(commit.date), tooltip: commit.author },
                    { tag: commit.hash },
                  ],
                  <Action.CopyToClipboard title="Copy Commit Hash" content={commit.hash} />,
                )
              : null}
            {row(
              "config",
              "Config File",
              Icon.Cog,
              [
                {
                  text: info.data?.configFile
                    ? tildify(info.data.configFile, HOME)
                    : info.isLoading
                      ? "Loading…"
                      : "None",
                },
              ],
              info.data?.configFile ? <PathActions path={info.data.configFile} /> : undefined,
            )}
          </List.Section>
          <List.Section title="State">
            {row(
              "managed",
              "Managed Entries",
              Icon.Layers,
              counts
                ? [
                    {
                      text: `${counts.file} files · ${counts.dir} dirs · ${counts.symlink} symlinks · ${counts.script} scripts`,
                    },
                    { tag: `${counts.encrypted} encrypted` },
                    { tag: `${counts.template} templates` },
                  ]
                : managed.isLoading
                  ? loading
                  : unavailable,
            )}
            {row(
              "drift",
              "Pending Changes",
              status.data && status.data.length > 0 ? Icon.ExclamationMark : Icon.CheckCircle,
              status.data
                ? status.data.length === 0
                  ? [{ tag: { value: "in sync", color: Color.Green } }]
                  : [
                      { text: `${plural(countApplicable(status.data), "target")} will change` },
                      { tag: { value: String(status.data.length), color: Color.Orange } },
                    ]
                : status.isLoading
                  ? loading
                  : unavailable,
            )}
          </List.Section>
          <List.Section title="Environment">
            {row(
              "version",
              "chezmoi",
              Icon.Info,
              version.data
                ? [
                    { text: version.data.version },
                    ...(version.data.commit ? [{ tag: version.data.commit.slice(0, 7) }] : []),
                  ]
                : version.isLoading
                  ? loading
                  : unavailable,
            )}
            {row("host", "Host", Icon.ComputerChip, [
              {
                text:
                  [info.data?.hostname, [info.data?.os, info.data?.arch].filter(Boolean).join("/")]
                    .filter(Boolean)
                    .join(" · ") || "Unknown",
              },
            ])}
          </List.Section>
          <List.Section title="Go To">
            {COMMANDS.map((command) => (
              <List.Item
                key={command.name}
                title={command.title}
                icon={command.icon}
                actions={
                  <ActionPanel>
                    <Action
                      title={command.title}
                      icon={command.icon}
                      onAction={() => launchCommand({ name: command.name, type: LaunchType.UserInitiated })}
                    />
                    {refreshAction}
                  </ActionPanel>
                }
              />
            ))}
          </List.Section>
        </>
      )}
    </List>
  );
}
