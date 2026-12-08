import { Action, ActionPanel, Color, Icon, List } from "@raycast/api";
import { usePromise } from "@raycast/utils";
import { useMemo, useRef, useState } from "react";
import { ErrorEmptyView } from "./components/ErrorView.tsx";
import { TargetActions } from "./components/TargetActions.tsx";
import { tildify } from "./lib/format.ts";
import { matchesType, TYPE_FILTERS } from "./lib/managed.ts";
import type { EntryKind, TypeFilter } from "./lib/managed.ts";
import { getClient, HOME, statusExcludeTypes } from "./runtime.ts";

const KIND_ICON: Record<EntryKind, Icon> = {
  file: Icon.Document,
  dir: Icon.Folder,
  symlink: Icon.Link,
  script: Icon.Terminal,
};

export default function Command() {
  const [filter, setFilter] = useState<TypeFilter>("all");
  const abortable = useRef<AbortController | null>(null);
  const managed = usePromise(async () => (await getClient()).managed(abortable.current?.signal), [], {
    abortable,
    failureToastOptions: { title: "Could not list managed entries" },
  });
  // Drift is a nicety: failures here never block browsing.
  const statusAbort = useRef<AbortController | null>(null);
  const status = usePromise(
    async () => (await getClient()).status(statusExcludeTypes(), statusAbort.current?.signal),
    [],
    {
      abortable: statusAbort,
      onError: () => undefined,
    },
  );
  const drift = useMemo(() => new Map((status.data ?? []).map((entry) => [entry.path, entry])), [status.data]);
  const entries = useMemo(
    () => (managed.data ?? []).filter((entry) => matchesType(entry, filter)),
    [managed.data, filter],
  );
  const refresh = () => {
    managed.revalidate();
    status.revalidate();
  };

  return (
    <List
      isLoading={managed.isLoading}
      searchBarPlaceholder="Search managed targets"
      searchBarAccessory={
        <List.Dropdown tooltip="Entry Type" value={filter} onChange={(value) => setFilter(value as TypeFilter)}>
          {TYPE_FILTERS.map((item) => (
            <List.Dropdown.Item key={item.value} value={item.value} title={item.title} />
          ))}
        </List.Dropdown>
      }
    >
      {managed.error ? (
        <ErrorEmptyView error={managed.error} onRetry={refresh} />
      ) : (
        <List.EmptyView
          icon={Icon.MagnifyingGlass}
          title="No Managed Entries"
          description="Nothing matches this filter."
        />
      )}
      {entries.map((entry) => {
        const changed = drift.get(entry.target);
        return (
          <List.Item
            key={entry.name}
            title={entry.name}
            subtitle={entry.sourceRelative && entry.sourceRelative !== entry.name ? entry.sourceRelative : undefined}
            keywords={[entry.target, entry.sourceRelative ?? "", ...entry.tags]}
            icon={KIND_ICON[entry.kind]}
            accessories={[
              ...(changed ? [{ tag: { value: changed.label, color: Color.Orange } }] : []),
              ...entry.tags
                .slice(0, 3)
                .map((tag) => ({ tag: { value: tag, color: tag === "encrypted" ? Color.Red : Color.SecondaryText } })),
            ]}
            actions={
              <ActionPanel>
                <TargetActions target={entry.target} status={changed} managed={entry} onRefresh={refresh} />
                <ActionPanel.Section>
                  <Action.CopyToClipboard title="Copy Relative Path" content={tildify(entry.target, HOME)} />
                </ActionPanel.Section>
              </ActionPanel>
            }
          />
        );
      })}
    </List>
  );
}
