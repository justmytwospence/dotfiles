import { Action, ActionPanel, Detail, Icon, List, Keyboard } from "@raycast/api";
import { ChezmoiError } from "../lib/chezmoi.ts";
import { fence, stripAnsi } from "../lib/format.ts";

export function errorText(error: unknown): { title: string; output?: string } {
  if (error instanceof ChezmoiError) {
    return { title: stripAnsi(error.message).slice(0, 200), output: error.output || undefined };
  }
  return { title: error instanceof Error ? error.message : String(error) };
}

function FullError({ title, output }: { title: string; output?: string }) {
  return (
    <Detail
      navigationTitle="Error Output"
      markdown={`# ${title.replace(/\n/g, " ")}\n\n${output ? fence(stripAnsi(output)) : ""}`}
      actions={
        <ActionPanel>
          <Action.CopyToClipboard title="Copy Error Output" content={output ?? title} />
        </ActionPanel>
      }
    />
  );
}

/** Empty view for a failed load, with the real error text and a Retry action. */
export function ErrorEmptyView({
  error,
  onRetry,
  extra,
}: {
  error: unknown;
  onRetry: () => void;
  extra?: React.ReactNode;
}) {
  const { title, output } = errorText(error);
  return (
    <List.EmptyView
      icon={Icon.ExclamationMark}
      title="chezmoi Reported an Error"
      description={title}
      actions={
        <ActionPanel>
          <Action
            title="Retry"
            icon={Icon.ArrowClockwise}
            onAction={onRetry}
            shortcut={Keyboard.Shortcut.Common.Refresh}
          />
          {output && output !== title ? (
            <Action.Push
              title="Show Full Output"
              icon={Icon.Document}
              target={<FullError title={title} output={output} />}
            />
          ) : null}
          <Action.CopyToClipboard title="Copy Error" content={output ?? title} />
          {extra}
        </ActionPanel>
      }
    />
  );
}
