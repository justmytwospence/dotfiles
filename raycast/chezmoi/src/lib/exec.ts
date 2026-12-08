import { spawn } from "node:child_process";

export interface RunResult {
  code: number | null;
  signal: string | null;
  stdout: string;
  stderr: string;
  timedOut: boolean;
  /** Set when the process could not be started (for example ENOENT). */
  spawnError?: string;
}

export interface RunOptions {
  env: Record<string, string>;
  cwd?: string;
  timeoutMs?: number;
  signal?: AbortSignal;
  maxBytes?: number;
}

const DEFAULT_MAX_BYTES = 32 * 1024 * 1024;

function killTree(pid: number | undefined, signal: NodeJS.Signals) {
  if (!pid) return;
  try {
    // The child leads its own process group (detached), so this also reaches hooks and scripts.
    process.kill(-pid, signal);
  } catch {
    try {
      process.kill(pid, signal);
    } catch {
      /* already gone */
    }
  }
}

export interface StreamHandle {
  done: Promise<RunResult>;
  kill(): void;
}

/** Spawn without a shell, stream chunks to `onData`, and resolve with the final result. */
export function spawnStreaming(
  file: string,
  args: string[],
  options: RunOptions,
  onData?: (chunk: string, stream: "stdout" | "stderr") => void,
): StreamHandle {
  let child: ReturnType<typeof spawn> | undefined;
  let killTimer: ReturnType<typeof setTimeout> | undefined;
  let timeoutTimer: ReturnType<typeof setTimeout> | undefined;
  let timedOut = false;
  let killed = false;

  const kill = () => {
    if (killed) return;
    killed = true;
    killTree(child?.pid, "SIGTERM");
    killTimer = setTimeout(() => killTree(child?.pid, "SIGKILL"), 3000);
    killTimer.unref?.();
  };

  const done = new Promise<RunResult>((resolve) => {
    const maxBytes = options.maxBytes ?? DEFAULT_MAX_BYTES;
    let stdout = "";
    let stderr = "";
    let finished = false;
    const finish = (result: RunResult) => {
      if (finished) return;
      finished = true;
      if (killTimer) clearTimeout(killTimer);
      if (timeoutTimer) clearTimeout(timeoutTimer);
      options.signal?.removeEventListener("abort", kill);
      resolve(result);
    };

    try {
      child = spawn(file, args, {
        cwd: options.cwd,
        env: options.env,
        stdio: ["ignore", "pipe", "pipe"],
        detached: true,
      });
    } catch (error) {
      finish({
        code: null,
        signal: null,
        stdout,
        stderr,
        timedOut: false,
        spawnError: error instanceof Error ? error.message : String(error),
      });
      return;
    }

    child.stdout?.setEncoding("utf8");
    child.stderr?.setEncoding("utf8");
    child.stdout?.on("data", (chunk: string) => {
      if (stdout.length < maxBytes) stdout += chunk;
      onData?.(chunk, "stdout");
    });
    child.stderr?.on("data", (chunk: string) => {
      if (stderr.length < maxBytes) stderr += chunk;
      onData?.(chunk, "stderr");
    });
    child.on("error", (error) => {
      finish({ code: null, signal: null, stdout, stderr, timedOut, spawnError: error.message });
    });
    child.on("close", (code, signal) => {
      finish({ code, signal, stdout, stderr, timedOut });
    });

    if (options.timeoutMs) {
      timeoutTimer = setTimeout(() => {
        timedOut = true;
        kill();
      }, options.timeoutMs);
    }
    if (options.signal) {
      if (options.signal.aborted) kill();
      else options.signal.addEventListener("abort", kill, { once: true });
    }
  });

  return { done, kill };
}

export function runCapture(file: string, args: string[], options: RunOptions): Promise<RunResult> {
  return spawnStreaming(file, args, options).done;
}
