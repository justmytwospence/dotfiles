import { Action, ActionPanel, Color, Icon, List, Keyboard } from "@raycast/api";
import { usePromise } from "@raycast/utils";
import { useRef } from "react";
import { ErrorEmptyView } from "./components/ErrorView.tsx";
import { groupDoctor, summarizeDoctor } from "./lib/doctor.ts";
import type { DoctorResult } from "./lib/doctor.ts";
import { getClient } from "./runtime.ts";

const STYLE: Record<DoctorResult, { icon: Icon; color: Color }> = {
  ok: { icon: Icon.CheckCircle, color: Color.Green },
  info: { icon: Icon.Info, color: Color.Blue },
  warning: { icon: Icon.Warning, color: Color.Yellow },
  error: { icon: Icon.XMarkCircle, color: Color.Red },
  failed: { icon: Icon.XMarkCircle, color: Color.Red },
};

export default function Command() {
  const abortable = useRef<AbortController | null>(null);
  const { data, isLoading, error, revalidate } = usePromise(
    async () => (await getClient()).doctor(abortable.current?.signal),
    [],
    {
      abortable,
      failureToastOptions: { title: "chezmoi doctor failed" },
    },
  );
  const groups = groupDoctor(data?.rows ?? []);
  const summary = data ? summarizeDoctor(data.rows) : undefined;

  return (
    <List isLoading={isLoading} isShowingDetail={groups.length > 0} searchBarPlaceholder="Filter checks">
      {error ? <ErrorEmptyView error={error} onRetry={revalidate} /> : null}
      {groups.map((group) => (
        <List.Section key={group.result} title={group.title} subtitle={String(group.rows.length)}>
          {group.rows.map((row) => {
            const style = STYLE[row.result];
            return (
              <List.Item
                key={row.check}
                title={row.check}
                keywords={[row.message, row.result]}
                icon={{ source: style.icon, tintColor: style.color }}
                detail={
                  <List.Item.Detail
                    markdown={`**${row.check}**\n\n${row.message || "_No message._"}`}
                    metadata={
                      <List.Item.Detail.Metadata>
                        <List.Item.Detail.Metadata.TagList title="Result">
                          <List.Item.Detail.Metadata.TagList.Item text={row.result} color={style.color} />
                        </List.Item.Detail.Metadata.TagList>
                        {summary ? (
                          <List.Item.Detail.Metadata.Label
                            title="Overall"
                            text={`${summary.ok} ok, ${summary.info} info, ${summary.warning} warning, ${summary.error + summary.failed} errors`}
                          />
                        ) : null}
                      </List.Item.Detail.Metadata>
                    }
                  />
                }
                actions={
                  <ActionPanel>
                    <Action.CopyToClipboard title="Copy Message" content={row.message} />
                    <Action.CopyToClipboard
                      title="Copy Full Output"
                      content={data?.raw ?? ""}
                      shortcut={Keyboard.Shortcut.Common.Copy}
                    />
                    <Action
                      title="Run Again"
                      icon={Icon.ArrowClockwise}
                      shortcut={Keyboard.Shortcut.Common.Refresh}
                      onAction={revalidate}
                    />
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
