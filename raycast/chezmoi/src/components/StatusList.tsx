import { Action, ActionPanel, Color, Icon, List, Keyboard } from "@raycast/api";
import type { ManagedEntry } from "../lib/managed.ts";
import { groupBySection } from "../lib/status.ts";
import type { StatusEntry, StatusSection } from "../lib/status.ts";
import { tildify } from "../lib/format.ts";
import { HOME } from "../runtime.ts";
import { ErrorEmptyView } from "./ErrorView.tsx";
import { TargetActions } from "./TargetActions.tsx";

const SECTION_STYLE: Record<StatusSection, { icon: Icon; color: Color }> = {
  conflict: { icon: Icon.ExclamationMark, color: Color.Orange },
  pending: { icon: Icon.ArrowRightCircle, color: Color.Blue },
  scripts: { icon: Icon.Terminal, color: Color.Purple },
  local: { icon: Icon.Pencil, color: Color.Yellow },
};

interface Props {
  entries: StatusEntry[] | undefined;
  managed?: Map<string, ManagedEntry>;
  isLoading: boolean;
  error?: unknown;
  onRefresh: () => void;
  emptyTitle?: string;
  emptyIcon?: Icon;
  emptyDescription?: string;
  navigationTitle?: string;
  /** Extra list-level content shown above the groups, such as a verify failure note. */
  children?: React.ReactNode;
}

export function StatusList({
  entries,
  managed,
  isLoading,
  error,
  onRefresh,
  emptyTitle,
  emptyIcon,
  emptyDescription,
  navigationTitle,
  children,
}: Props) {
  const groups = groupBySection(entries ?? []);
  return (
    <List isLoading={isLoading} searchBarPlaceholder="Filter changed targets" navigationTitle={navigationTitle}>
      {children}
      {error ? (
        <ErrorEmptyView error={error} onRetry={onRefresh} />
      ) : !isLoading && groups.length === 0 ? (
        <List.EmptyView
          icon={emptyIcon ?? Icon.CheckCircle}
          title={emptyTitle ?? "Everything Is in Sync"}
          description={emptyDescription ?? "No target differs from its source."}
          actions={
            <ActionPanel>
              <Action
                title="Refresh"
                icon={Icon.ArrowClockwise}
                shortcut={Keyboard.Shortcut.Common.Refresh}
                onAction={onRefresh}
              />
            </ActionPanel>
          }
        />
      ) : null}
      {groups.map((group) => (
        <List.Section key={group.section} title={group.title} subtitle={String(group.entries.length)}>
          {group.entries.map((entry) => {
            const style = SECTION_STYLE[entry.section];
            const managedEntry = managed?.get(entry.path);
            return (
              <List.Item
                key={entry.path}
                title={tildify(entry.path, HOME)}
                keywords={[entry.path, entry.label, entry.code]}
                icon={{ source: style.icon, tintColor: style.color }}
                accessories={[
                  ...(managedEntry?.attributes.encrypted
                    ? [{ tag: { value: "encrypted", color: Color.SecondaryText } }]
                    : []),
                  { text: entry.label },
                  {
                    tag: { value: entry.code.replace(/ /g, "·"), color: style.color },
                    tooltip: "Column 1: changed since chezmoi wrote it. Column 2: what apply will do.",
                  },
                ]}
                actions={
                  <ActionPanel>
                    <TargetActions target={entry.path} status={entry} managed={managedEntry} onRefresh={onRefresh} />
                  </ActionPanel>
                }
              />
            );
          })}
        </List.Section>
      ))}
    </List>
  );
}
