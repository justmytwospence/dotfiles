import { Action, ActionPanel, Detail, Icon, List, showToast, Toast, Keyboard } from "@raycast/api";
import { showFailureToast, usePromise } from "@raycast/utils";
import { CommandItem } from "./components/CustomCommands.tsx";
import { EXAMPLE_COMMANDS } from "./lib/commands.ts";
import { fence } from "./lib/format.ts";
import { createExampleCommandsFile, loadCommandsFile, openInEditor } from "./runtime.ts";

const FORMAT_HELP = `# Custom Commands File

A JSON file with a \`commands\` array. Each command is an argv array: **no shell is involved**, so quoting is never an issue.

| Key | Meaning |
| --- | --- |
| \`id\`, \`title\` | required; \`subtitle\`, \`icon\` (a Raycast icon name such as \`Hammer\`) optional |
| \`argv\` | required: program and arguments, for example \`["chezmoi", "git", "--", "status"]\` |
| \`cwd\` | working directory; supports \`~\`, \`{home}\`, \`{workingTree}\`, \`{sourceDir}\` |
| \`env\` | extra environment variables |
| \`mode\` | \`"output"\` streams into Raycast; \`"terminal"\` opens your terminal |
| \`confirm\` | \`true\` or a message: ask before running |
| \`destructive\` | \`true\` styles the confirmation as dangerous |
| \`arguments\` | prompts shown in a form first; \`{name}\` in argv, cwd and env is replaced |

An argument has \`name\`, \`title\`, \`type\` (\`text\` or \`dropdown\`), optional \`optional\`, \`placeholder\`, and for dropdowns \`options\` or \`optionsArgv\` (stdout lines become options; \`value<TAB>title\` is allowed).
A token that is a whole argv element and has an empty optional value is dropped. Write \`\\{name}\` for a literal \`{name}\`.

Top-level \`"overrides": { "apply": "<id>", "update": "<id>" }\` redirects the Apply and Update commands to one of your commands. Top-level keys starting with \`_\` are ignored.

## Example

${fence(EXAMPLE_COMMANDS, "json")}
`;

function FormatHelp() {
  return (
    <Detail
      markdown={FORMAT_HELP}
      actions={
        <ActionPanel>
          <Action.CopyToClipboard title="Copy Example File" content={EXAMPLE_COMMANDS} />
        </ActionPanel>
      }
    />
  );
}

export default function Command() {
  const { data, isLoading, revalidate } = usePromise(loadCommandsFile, []);

  const create = async () => {
    try {
      const path = await createExampleCommandsFile();
      await showToast({ style: Toast.Style.Success, title: "Created example file", message: path });
      revalidate();
      await openInEditor(path);
    } catch (error) {
      await showFailureToast(error, { title: "Could not create the commands file" });
    }
  };

  const reload = (
    <Action
      title="Reload File"
      icon={Icon.ArrowClockwise}
      shortcut={Keyboard.Shortcut.Common.Refresh}
      onAction={revalidate}
    />
  );

  if (data?.state === "missing") {
    return (
      <List isLoading={isLoading}>
        <List.EmptyView
          icon={Icon.Terminal}
          title="No Custom Commands Yet"
          description={`Define repository-specific commands in ${data.path}. Each command is an argv array, with optional arguments and terminal mode.`}
          actions={
            <ActionPanel>
              <Action title="Create Example File" icon={Icon.NewDocument} onAction={create} />
              <Action.Push title="Show File Format" icon={Icon.Info} target={<FormatHelp />} />
              <Action.CopyToClipboard title="Copy Example File" content={EXAMPLE_COMMANDS} />
              {reload}
            </ActionPanel>
          }
        />
      </List>
    );
  }

  if (data?.state === "invalid") {
    return (
      <List isLoading={isLoading}>
        <List.Section title={`Problems in ${data.path}`} subtitle={String(data.errors.length)}>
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
                    onAction={() => openInEditor(data.path)}
                  />
                  <Action.CopyToClipboard title="Copy All Errors" content={data.errors.join("\n")} />
                  <Action.Push title="Show File Format" icon={Icon.Info} target={<FormatHelp />} />
                  {reload}
                </ActionPanel>
              }
            />
          ))}
        </List.Section>
      </List>
    );
  }

  const overrides = data?.state === "ok" ? data.config.overrides : {};
  return (
    <List isLoading={isLoading} searchBarPlaceholder="Search custom commands">
      <List.EmptyView
        icon={Icon.Terminal}
        title="No Commands Defined"
        description={data ? `Add commands to ${data.path}.` : undefined}
        actions={
          <ActionPanel>
            <Action.Push title="Show File Format" icon={Icon.Info} target={<FormatHelp />} />
            {reload}
          </ActionPanel>
        }
      />
      {data?.state === "ok"
        ? data.config.commands.map((command) => {
            const redirects = [
              overrides.apply === command.id ? "replaces apply" : "",
              overrides.update === command.id ? "replaces update" : "",
            ].filter(Boolean);
            return (
              <CommandItem key={command.id} command={command} note={redirects.join(", ") || undefined} extra={reload} />
            );
          })
        : null}
    </List>
  );
}
