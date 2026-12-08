import { Action, ActionPanel, Color, Detail, Icon, showToast, Toast, useNavigation, Keyboard } from "@raycast/api";
import { useEffect, useRef, useState } from "react";
import type { StreamHandle } from "../lib/exec.ts";
import type { RunResult } from "../lib/exec.ts";
import { fence, formatDuration, normalizeOutput, tildify } from "../lib/format.ts";
import { HOME } from "../runtime.ts";

export interface RunSpec {
  /** Short name used in toasts, for example "chezmoi apply". */
  title: string;
  /** The command line shown to the user and copied by "Copy Command". */
  commandLine: string;
  cwd?: string;
  /** Start the process; chunks are reported through `onData`. */
  start(onData: (chunk: string) => void): StreamHandle;
  /** Called once with the result, for example to refresh the list underneath. */
  onFinish?(result: RunResult): void;
}

type Phase = "running" | "succeeded" | "failed" | "cancelled";

const MAX_SHOWN = 120_000;

/** Streams a child process into a Detail view. The child is killed when the view unmounts. */
export function RunView({ spec }: { spec: RunSpec }) {
  const { pop } = useNavigation();
  const [output, setOutput] = useState("");
  const [phase, setPhase] = useState<Phase>("running");
  const [exitCode, setExitCode] = useState<number | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const handle = useRef<StreamHandle | undefined>(undefined);
  const cancelled = useRef(false);

  useEffect(() => {
    const startedAt = Date.now();
    let buffer = "";
    let dirty = false;
    let toast: Toast | undefined;
    let finished = false;

    const flush = () => {
      if (!dirty) return;
      dirty = false;
      setOutput(buffer);
    };
    const interval = setInterval(() => {
      flush();
      const seconds = Date.now() - startedAt;
      setElapsed(seconds);
      if (toast && !finished) toast.message = formatDuration(seconds);
    }, 250);

    showToast({ style: Toast.Style.Animated, title: `Running ${spec.title}`, message: "0s" }).then((t) => {
      if (finished) t.hide();
      else toast = t;
    });

    let started: StreamHandle;
    try {
      started = spec.start((chunk) => {
        buffer += chunk;
        dirty = true;
      });
    } catch (error) {
      buffer += `Could not start: ${error instanceof Error ? error.message : String(error)}\n`;
      finished = true;
      clearInterval(interval);
      setOutput(buffer);
      setPhase("failed");
      showToast({ style: Toast.Style.Failure, title: `${spec.title} could not start`, message: buffer.trim() });
      return;
    }
    handle.current = started;

    started.done.then((result) => {
      finished = true;
      clearInterval(interval);
      const duration = Date.now() - startedAt;
      if (result.spawnError) buffer += `\nCould not run the command: ${result.spawnError}\n`;
      dirty = true;
      flush();
      setElapsed(duration);
      setExitCode(result.code);
      const wasCancelled = cancelled.current;
      const ok = result.code === 0 && !result.spawnError;
      setPhase(wasCancelled ? "cancelled" : ok ? "succeeded" : "failed");
      const message =
        result.code === null
          ? `${result.signal ?? "stopped"} · ${formatDuration(duration)}`
          : `exit code ${result.code} · ${formatDuration(duration)}`;
      const final = wasCancelled
        ? { style: Toast.Style.Failure, title: `${spec.title} cancelled`, message }
        : ok
          ? { style: Toast.Style.Success, title: `${spec.title} finished`, message }
          : { style: Toast.Style.Failure, title: `${spec.title} failed`, message };
      if (toast) {
        toast.style = final.style;
        toast.title = final.title;
        toast.message = final.message;
      } else {
        showToast(final);
      }
      spec.onFinish?.(result);
    });

    return () => {
      clearInterval(interval);
      if (!finished) {
        cancelled.current = true;
        started.kill();
        toast?.hide();
      }
    };
    // The run starts exactly once per mount.
  }, []);

  const text = normalizeOutput(output);
  const shown = text.length > MAX_SHOWN ? `[earlier output not shown]\n${text.slice(-MAX_SHOWN)}` : text;
  const statusLabel =
    phase === "running"
      ? "Running"
      : phase === "succeeded"
        ? "Succeeded"
        : phase === "cancelled"
          ? "Cancelled"
          : "Failed";
  const statusColor =
    phase === "running"
      ? Color.Blue
      : phase === "succeeded"
        ? Color.Green
        : phase === "cancelled"
          ? Color.Orange
          : Color.Red;
  const header =
    phase === "running"
      ? "Running…"
      : phase === "succeeded"
        ? "Finished"
        : phase === "cancelled"
          ? "Cancelled"
          : "Failed";

  return (
    <Detail
      navigationTitle={spec.title}
      isLoading={phase === "running"}
      markdown={`# ${header}\n\n${shown.trim() === "" ? (phase === "running" ? "_Waiting for output…_" : "_No output._") : fence(shown)}`}
      metadata={
        <Detail.Metadata>
          <Detail.Metadata.TagList title="Status">
            <Detail.Metadata.TagList.Item text={statusLabel} color={statusColor} />
          </Detail.Metadata.TagList>
          <Detail.Metadata.Label title="Command" text={spec.commandLine} />
          {spec.cwd ? <Detail.Metadata.Label title="Directory" text={tildify(spec.cwd, HOME)} /> : null}
          <Detail.Metadata.Label title="Elapsed" text={formatDuration(elapsed)} />
          {exitCode !== null ? <Detail.Metadata.Label title="Exit Code" text={String(exitCode)} /> : null}
        </Detail.Metadata>
      }
      actions={
        <ActionPanel>
          {phase === "running" ? (
            <Action
              title="Cancel Command"
              icon={Icon.Stop}
              style={Action.Style.Destructive}
              shortcut={{ modifiers: ["ctrl"], key: "c" }}
              onAction={() => {
                cancelled.current = true;
                handle.current?.kill();
              }}
            />
          ) : (
            <Action title="Close" icon={Icon.XMarkCircle} onAction={pop} />
          )}
          <Action.CopyToClipboard title="Copy Output" content={text} shortcut={Keyboard.Shortcut.Common.Copy} />
          <Action.CopyToClipboard title="Copy Command" content={spec.commandLine} />
        </ActionPanel>
      }
    />
  );
}
