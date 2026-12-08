/// <reference types="@raycast/api">

/* 🚧 🚧 🚧
 * This file is auto-generated from the extension's manifest.
 * Do not modify manually. Instead, update the `package.json` file.
 * 🚧 🚧 🚧 */

/* eslint-disable @typescript-eslint/ban-types */

type ExtensionPreferences = {
  /** chezmoi Binary - Absolute path to the chezmoi binary. Leave empty to search Homebrew, ~/.local/bin, ~/bin, ~/go/bin and your login shell's PATH. */
  "chezmoiPath"?: string,
  /** Editor - Application used to open source files. Falls back to the default application for the file type. */
  "editorApp"?: import("@raycast/api").Application,
  /** Terminal - Terminal used by custom commands in terminal mode, and to open the source directory. Ghostty, Terminal and iTerm are supported; other apps get the command copied to the clipboard. */
  "terminalApp"?: import("@raycast/api").Application,
  /** Custom Commands File - JSON file describing repository-specific commands. See the README for the format. */
  "customCommandsFile": string,
  /** Diff Exclude Types - Comma-separated chezmoi entry types left out of diffs (all, dirs, files, remove, scripts, symlinks, always, encrypted, externals, templates). Encrypted entries are always excluded. */
  "diffExcludeTypes": string,
  /** Hidden Diff Targets - Comma-separated glob patterns (for example ~/.ssh/**, *.env). Matching targets never show a diff. */
  "hiddenTargets"?: string,
  /** Diff Redaction - Replaces values after password, token, secret and similar keys, PEM blocks and long high-entropy strings with a placeholder. */
  "redactDiffs": boolean,
  /** Scripts - Pass --exclude scripts to chezmoi apply and chezmoi update. */
  "excludeScriptsFromApply": boolean,
  /** Verify - Pass --exclude scripts to chezmoi verify and to the status listing shown after a failed verify. */
  "excludeScriptsFromVerify": boolean
}

/** Preferences accessible in all the extension's commands */
declare type Preferences = ExtensionPreferences

declare namespace Preferences {
  /** Preferences accessible in the `overview` command */
  export type Overview = ExtensionPreferences & {}
  /** Preferences accessible in the `status` command */
  export type Status = ExtensionPreferences & {}
  /** Preferences accessible in the `managed` command */
  export type Managed = ExtensionPreferences & {}
  /** Preferences accessible in the `verify` command */
  export type Verify = ExtensionPreferences & {}
  /** Preferences accessible in the `doctor` command */
  export type Doctor = ExtensionPreferences & {}
  /** Preferences accessible in the `apply` command */
  export type Apply = ExtensionPreferences & {}
  /** Preferences accessible in the `update` command */
  export type Update = ExtensionPreferences & {}
  /** Preferences accessible in the `custom-commands` command */
  export type CustomCommands = ExtensionPreferences & {}
}

declare namespace Arguments {
  /** Arguments passed to the `overview` command */
  export type Overview = {}
  /** Arguments passed to the `status` command */
  export type Status = {}
  /** Arguments passed to the `managed` command */
  export type Managed = {}
  /** Arguments passed to the `verify` command */
  export type Verify = {}
  /** Arguments passed to the `doctor` command */
  export type Doctor = {}
  /** Arguments passed to the `apply` command */
  export type Apply = {}
  /** Arguments passed to the `update` command */
  export type Update = {}
  /** Arguments passed to the `custom-commands` command */
  export type CustomCommands = {}
}

