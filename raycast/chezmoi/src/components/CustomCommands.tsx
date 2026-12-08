import {
  Action,
  ActionPanel,
  Alert,
  confirmAlert,
  Color,
  Form,
  Icon,
  List,
  showToast,
  Toast,
  useNavigation,
  Keyboard,
} from "@raycast/api";
import { showFailureToast } from "@raycast/utils";
import { useEffect, useState } from "react";
import { existsSync } from "node:fs";
import {
  buildArgv,
  buildCwd,
  buildEnv,
  buildInvocation,
  confirmMessage,
  parseOptionLines,
  validateValues,
} from "../lib/commands.ts";
import type { CommandArgument, CustomCommand } from "../lib/commands.ts";
import { childEnv } from "../lib/env.ts";
import { runCapture, spawnStreaming } from "../lib/exec.ts";
import { commandLine } from "../lib/format.ts";
import { commandsFilePath, commandTokens, HOME, openInEditor, resolveProgram, runInTerminal } from "../runtime.ts";
import { RunView } from "./RunView.tsx";

const NONE = "__none__";

export function commandIcon(command: CustomCommand): Icon {
  return (
    (command.icon && Icon[command.icon as keyof typeof Icon]) ||
    (command.mode === "terminal" ? Icon.Terminal : Icon.Play)
  );
}

/** Run a command (after its arguments are collected): confirm, then stream into Raycast or open the terminal. */
export function useRunCommand() {
  const { push } = useNavigation();
  return async (command: CustomCommand, values: Record<string, string>) => {
    try {
      const tokens = await commandTokens();
      const invocation = buildInvocation(command, { home: HOME, ...tokens, values });
      const program = await resolveProgram(invocation.argv[0]);
      const argv = [program, ...invocation.argv.slice(1)];
      if (invocation.cwd && !existsSync(invocation.cwd)) {
        await showToast({
          style: Toast.Style.Failure,
          title: "Working directory does not exist",
          message: invocation.cwd,
        });
        return;
      }
      const message = confirmMessage(command);
      if (message !== undefined) {
        const confirmed = await confirmAlert({
          title: command.title,
          message: `${message}\n\n${command.cwd ? `In ${invocation.cwd}\n` : ""}$ ${commandLine(argv)}`,
          icon: command.destructive ? Icon.ExclamationMark : Icon.Play,
          primaryAction: {
            title: "Run",
            style: command.destructive ? Alert.ActionStyle.Destructive : Alert.ActionStyle.Default,
          },
        });
        if (!confirmed) return;
      }
      if (command.mode === "terminal") {
        await runInTerminal(argv, invocation.cwd, invocation.env);
        return;
      }
      const env = { ...childEnv(HOME), ...invocation.env };
      push(
        <RunView
          spec={{
            title: command.title,
            commandLine: commandLine(argv),
            cwd: invocation.cwd,
            start: (onData) =>
              spawnStreaming(argv[0], argv.slice(1), { env, cwd: invocation.cwd }, (chunk) => onData(chunk)),
          }}
        />,
      );
    } catch (error) {
      await showFailureToast(error, { title: `Could not run ${command.title}` });
    }
  };
}

async function loadOptions(
  argument: CommandArgument,
  command: CustomCommand,
): Promise<{ value: string; title: string }[]> {
  if (argument.options) return argument.options.map((value) => ({ value, title: value }));
  if (!argument.optionsArgv) return [];
  const ctx = { home: HOME, ...(await commandTokens()), values: {} };
  const argv = buildArgv(argument.optionsArgv, [], ctx);
  const cwd = buildCwd(command.cwd, ctx);
  const program = await resolveProgram(argv[0]);
  const result = await runCapture(program, argv.slice(1), {
    env: { ...childEnv(HOME), ...buildEnv(command.env, ctx) },
    cwd: cwd && existsSync(cwd) ? cwd : undefined,
    timeoutMs: 30_000,
  });
  if (result.spawnError || result.code !== 0) {
    throw new Error((result.stderr || result.spawnError || `exited with code ${result.code}`).trim().split("\n").pop());
  }
  return parseOptionLines(result.stdout);
}

export function ArgumentsForm({ command }: { command: CustomCommand }) {
  const run = useRunCommand();
  const [options, setOptions] = useState<Record<string, { value: string; title: string }[]>>({});
  const [loadErrors, setLoadErrors] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(command.arguments.some((a) => a.type === "dropdown"));
  const [errors, setErrors] = useState<Record<string, string | undefined>>({});

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const loaded: Record<string, { value: string; title: string }[]> = {};
      const failed: Record<string, string> = {};
      await Promise.all(
        command.arguments
          .filter((argument) => argument.type === "dropdown")
          .map(async (argument) => {
            try {
              loaded[argument.name] = await loadOptions(argument, command);
            } catch (error) {
              loaded[argument.name] = [];
              failed[argument.name] = error instanceof Error ? error.message : String(error);
            }
          }),
      );
      if (cancelled) return;
      setOptions(loaded);
      setLoadErrors(failed);
      setLoading(false);
    })();
    return () => {
      cancelled = true;
    };
  }, [command]);

  async function submit(raw: Form.Values) {
    const values: Record<string, string> = {};
    const next: Record<string, string | undefined> = {};
    for (const argument of command.arguments) {
      const value = String(raw[argument.name] ?? "");
      values[argument.name] = value === NONE ? "" : argument.type === "text" ? value.trim() : value;
    }
    const byName = Object.fromEntries(Object.entries(options).map(([name, list]) => [name, list.map((o) => o.value)]));
    for (const message of validateValues(command, values, byName)) {
      const argument = command.arguments.find((a) => message.startsWith(a.title));
      if (argument) next[argument.name] = message;
    }
    setErrors(next);
    if (Object.values(next).some(Boolean)) return false;
    await run(command, values);
  }

  return (
    <Form
      isLoading={loading}
      navigationTitle={command.title}
      actions={
        <ActionPanel>
          <Action.SubmitForm
            title={command.mode === "terminal" ? "Run in Terminal" : "Run Command"}
            icon={Icon.Play}
            onSubmit={submit}
          />
        </ActionPanel>
      }
    >
      <Form.Description title={command.title} text={command.subtitle ?? commandLine(command.argv)} />
      {command.arguments.map((argument) =>
        argument.type === "text" ? (
          <Form.TextField
            key={argument.name}
            id={argument.name}
            title={argument.title}
            placeholder={argument.placeholder ?? (argument.optional ? "Optional" : undefined)}
            error={errors[argument.name]}
            onChange={() => errors[argument.name] && setErrors({ ...errors, [argument.name]: undefined })}
          />
        ) : (
          <Form.Dropdown
            key={argument.name}
            id={argument.name}
            title={argument.title}
            info={loadErrors[argument.name] ? `Could not load options: ${loadErrors[argument.name]}` : undefined}
            error={
              errors[argument.name] ??
              (loadErrors[argument.name] ? `Could not load options: ${loadErrors[argument.name]}` : undefined)
            }
            onChange={() => errors[argument.name] && setErrors({ ...errors, [argument.name]: undefined })}
          >
            {argument.optional ? <Form.Dropdown.Item value={NONE} title="None" /> : null}
            {(options[argument.name] ?? []).map((option) => (
              <Form.Dropdown.Item key={option.value} value={option.value} title={option.title} />
            ))}
          </Form.Dropdown>
        ),
      )}
    </Form>
  );
}

/** Primary action of a command: a form when it has arguments, otherwise confirm and run. */
export function RunCommandAction({ command, title }: { command: CustomCommand; title?: string }) {
  const run = useRunCommand();
  if (command.arguments.length > 0) {
    return <Action.Push title={title ?? "Run…"} icon={Icon.Play} target={<ArgumentsForm command={command} />} />;
  }
  return <Action title={title ?? "Run"} icon={Icon.Play} onAction={() => run(command, {})} />;
}

export function CommandItem({
  command,
  note,
  extra,
}: {
  command: CustomCommand;
  note?: string;
  extra?: React.ReactNode;
}) {
  return (
    <List.Item
      title={command.title}
      subtitle={command.subtitle}
      icon={commandIcon(command)}
      keywords={[command.id, ...command.argv]}
      accessories={[
        ...(note ? [{ tag: { value: note, color: Color.Blue } }] : []),
        ...(command.destructive ? [{ tag: { value: "destructive", color: Color.Red } }] : []),
        ...(command.arguments.length > 0
          ? [{ text: `${command.arguments.length} arg${command.arguments.length === 1 ? "" : "s"}` }]
          : []),
        { tag: command.mode === "terminal" ? "terminal" : "output" },
      ]}
      actions={
        <ActionPanel>
          <RunCommandAction command={command} />
          <Action.CopyToClipboard
            title="Copy Command Line"
            content={commandLine(command.argv)}
            shortcut={Keyboard.Shortcut.Common.Copy}
          />
          <Action
            title="Open Commands File in Editor"
            icon={Icon.Pencil}
            shortcut={Keyboard.Shortcut.Common.Open}
            onAction={() => openInEditor(commandsFilePath())}
          />
          {extra}
        </ActionPanel>
      }
    />
  );
}
