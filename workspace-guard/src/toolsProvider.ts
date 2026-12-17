import { text, tool, type Tool, type ToolsProviderController } from "@lmstudio/sdk";
import { spawn, spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync, promises as fs } from "node:fs";
import * as path from "node:path";
import { z } from "zod";
import { configSchematics } from "./config";
import { checkShellPolicy, clipText, ensureWorkspace, resolveInside } from "./core";

const MAX_OUTPUT_CHARS = 20_000;
const POWERSHELL = existsSync("C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe")
  ? "C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"
  : "powershell.exe";
const TASKKILL = existsSync("C:\\Windows\\System32\\taskkill.exe")
  ? "C:\\Windows\\System32\\taskkill.exe"
  : "taskkill";

type GuardConfig = {
  workspace: string;
  readOnly: boolean;
  allowShell: boolean;
  timeoutSeconds: number;
};

function readConfig(ctl: ToolsProviderController): GuardConfig {
  const config = ctl.getPluginConfig(configSchematics);
  const timeout = Math.round(Number(config.get("shell_timeout_seconds")) || 120);
  return {
    workspace: config.get("workspace"),
    readOnly: config.get("read_only"),
    allowShell: config.get("allow_shell"),
    timeoutSeconds: Math.min(3600, Math.max(1, timeout)),
  };
}

function errorText(error: unknown): string {
  return `Error: ${error instanceof Error ? error.message : String(error)}`;
}

function clampNumber(value: unknown, fallback: number, min: number, max: number): number {
  const n = Number(value);
  if (!Number.isFinite(n)) {
    return fallback;
  }
  return Math.max(min, Math.min(max, Math.trunc(n)));
}

function killProcessTree(pid: number | undefined): void {
  if (!pid) {
    return;
  }
  spawnSync(TASKKILL, ["/F", "/T", "/PID", String(pid)], {
    windowsHide: true,
    stdio: "ignore",
  });
}

async function runPowerShell(
  root: string,
  script: string,
  timeoutSeconds: number,
): Promise<string> {
  const tempDir = path.join(root, `.workspace-guard-tmp-${randomBytes(6).toString("hex")}`);
  const scriptPath = path.join(tempDir, "cmd.ps1");
  const header =
    "$OutputEncoding = [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)\n" +
    "$ProgressPreference = 'SilentlyContinue'\n";
  const scriptWithBom = "\uFEFF" + header + script;
  let timedOut = false;
  let child: ReturnType<typeof spawn> | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;

  try {
    await fs.mkdir(tempDir, { recursive: false });
    await fs.writeFile(scriptPath, scriptWithBom, "utf8");

    child = spawn(
      POWERSHELL,
      [
        "-NoLogo",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        scriptPath,
      ],
      {
        cwd: root,
        windowsHide: true,
        stdio: ["ignore", "pipe", "pipe"],
      },
    );

    let stdout = "";
    let stderr = "";
    child.stdout?.setEncoding("utf8");
    child.stderr?.setEncoding("utf8");
    child.stdout?.on("data", chunk => {
      stdout += chunk;
    });
    child.stderr?.on("data", chunk => {
      stderr += chunk;
    });

    timer = setTimeout(() => {
      timedOut = true;
      killProcessTree(child?.pid);
      child?.kill();
    }, timeoutSeconds * 1000);

    const result = await new Promise<{ code: number | null; error?: Error }>(resolve => {
      child?.once("error", error => resolve({ code: null, error }));
      child?.once("close", code => resolve({ code }));
    });
    if (timer) {
      clearTimeout(timer);
    }

    if (result.error) {
      return `Error running PowerShell: ${result.error.message}`;
    }
    const parts: string[] = [];
    if (timedOut) {
      parts.push(`Error: command timed out after ${timeoutSeconds}s.`);
    }
    parts.push(`exit_code: ${result.code ?? "null"}`);
    const out = stdout.trim();
    const err = stderr.trim();
    if (out) {
      parts.push(`stdout:\n${out}`);
    }
    if (err) {
      parts.push(`stderr:\n${err}`);
    }
    return clipText(parts.join("\n"), MAX_OUTPUT_CHARS);
  } finally {
    if (timer) {
      clearTimeout(timer);
    }
    await fs.rm(tempDir, { recursive: true, force: true }).catch(() => undefined);
  }
}

export async function toolsProvider(ctl: ToolsProviderController) {
  const tools: Tool[] = [];

  tools.push(
    tool({
      name: "workspace_info",
      description: text`
        Show the current plugin-configured workspace, whether it is read-only,
        whether PowerShell execution is allowed, and the Shell timeout.
      `,
      parameters: {},
      implementation: async () => {
        try {
          const cfg = readConfig(ctl);
          const root = await ensureWorkspace(cfg.workspace);
          return [
            `workspace: ${root}`,
            `read_only: ${cfg.readOnly}`,
            `allow_shell: ${cfg.allowShell}`,
            `shell_timeout_seconds: ${cfg.timeoutSeconds}`,
            "config scope: per-chat (LM Studio plugin settings)",
          ].join("\n");
        } catch (error) {
          return errorText(error);
        }
      },
    }),
  );

  tools.push(
    tool({
      name: "workspace_list_directory",
      description: text`
        List files/folders inside the configured workspace. Defaults to the
        workspace root. Paths outside the workspace are rejected.
      `,
      parameters: {
        path: z.string().optional(),
        limit: z.number().int().optional(),
      },
      implementation: async ({ path: userPath, limit }) => {
        try {
          const cfg = readConfig(ctl);
          const root = await ensureWorkspace(cfg.workspace);
          const target = await resolveInside(root, userPath ?? "", true);
          const stat = await fs.stat(target);
          if (!stat.isDirectory()) {
            return `Error: not a directory: ${target}`;
          }
          const maxEntries = clampNumber(limit, 200, 1, 1000);
          const entries = await fs.readdir(target, { withFileTypes: true });
          const items = await Promise.all(
            entries.map(async entry => {
              const fullPath = path.join(target, entry.name);
              let isDirectory = entry.isDirectory();
              let isLink = entry.isSymbolicLink();
              let size = -1;
              try {
                const entryStat = await fs.lstat(fullPath);
                isDirectory = entryStat.isDirectory();
                isLink = entryStat.isSymbolicLink();
                size = entryStat.size;
              } catch {
                // Ignore entries that disappear while listing.
              }
              return { name: entry.name, isDirectory, isLink, size };
            }),
          );
          items.sort((a, b) => {
            if (a.isDirectory !== b.isDirectory) {
              return a.isDirectory ? -1 : 1;
            }
            return a.name.toLowerCase().localeCompare(b.name.toLowerCase());
          });
          const lines = [`${target} (${items.length} entries)`];
          for (const item of items.slice(0, maxEntries)) {
            if (item.isLink) {
              lines.push(`[LINK] ${item.name}`);
            } else if (item.isDirectory) {
              lines.push(`[DIR ] ${item.name}`);
            } else {
              lines.push(`[FILE] ${item.name}  (${item.size} bytes)`);
            }
          }
          if (items.length > maxEntries) {
            lines.push(`... (${items.length - maxEntries} more entries)`);
          }
          return clipText(lines.join("\n"), MAX_OUTPUT_CHARS);
        } catch (error) {
          return errorText(error);
        }
      },
    }),
  );

  tools.push(
    tool({
      name: "workspace_read_file",
      description: text`
        Read a UTF-8 text file inside the configured workspace. The file path
        must resolve inside the workspace; symlinks/junctions inside the
        workspace are rejected.
      `,
      parameters: {
        path: z.string(),
        max_chars: z.number().int().optional(),
        offset: z.number().int().optional(),
      },
      implementation: async ({ path: userPath, max_chars, offset }) => {
        try {
          const cfg = readConfig(ctl);
          const root = await ensureWorkspace(cfg.workspace);
          const target = await resolveInside(root, userPath);
          const stat = await fs.stat(target);
          if (stat.isDirectory()) {
            return `Error: ${target} is a directory`;
          }
          const maxChars = clampNumber(max_chars, 20_000, 1, 200_000);
          const start = clampNumber(offset, 0, 0, Number.MAX_SAFE_INTEGER);
          const content = await fs.readFile(target, "utf8");
          const slice = content.slice(start, start + maxChars + 1);
          const truncated = slice.length > maxChars;
          const visible = truncated ? slice.slice(0, maxChars) : slice;
          const header =
            `file: ${target}\noffset: ${start}\n` +
            (truncated ? "(more content exists; increase offset or max_chars)\n" : "");
          return clipText(header + "\n" + visible, MAX_OUTPUT_CHARS);
        } catch (error) {
          return errorText(error);
        }
      },
    }),
  );

  tools.push(
    tool({
      name: "workspace_write_file",
      description: text`
        Write UTF-8 text to a file inside the configured workspace, creating
        parent folders inside the workspace. Rejected in read-only mode.
      `,
      parameters: {
        path: z.string(),
        content: z.string(),
      },
      implementation: async ({ path: userPath, content }) => {
        try {
          const cfg = readConfig(ctl);
          if (cfg.readOnly) {
            return "Error: workspace is read-only (read_only=true in plugin settings).";
          }
          const root = await ensureWorkspace(cfg.workspace);
          const target = await resolveInside(root, userPath);
          await fs.mkdir(path.dirname(target), { recursive: true });
          // Recheck after creating parents to catch a symlink race.
          await resolveInside(root, target);
          await fs.writeFile(target, content, "utf8");
          return `Wrote ${content.length} characters to ${target}`;
        } catch (error) {
          return errorText(error);
        }
      },
    }),
  );

  tools.push(
    tool({
      name: "workspace_run_powershell",
      description: text`
        Run PowerShell with the workspace as its current directory and under
        the workspace path policy. Paths must be relative to the workspace.
        Absolute drive paths, UNC/provider paths, environment variables,
        home-directory shortcuts, '..' traversal and common process-launch or
        dynamic-code constructs are rejected.

        This is a best-effort tool-level screen, not an OS sandbox. Settings
        can disable Shell entirely for a strict files-only workspace.
      `,
      parameters: {
        script: z.string(),
        timeout_seconds: z.number().int().min(0).max(3600).optional(),
      },
      implementation: async ({ script, timeout_seconds }) => {
        try {
          const cfg = readConfig(ctl);
          if (!script.trim()) {
            return "Error: script is empty.";
          }
          if (cfg.readOnly) {
            return "Error: Shell execution is disabled while the workspace is read-only.";
          }
          if (!cfg.allowShell) {
            return "Error: Shell execution is disabled (allow_shell=false in plugin settings).";
          }
          const blocked = checkShellPolicy(script);
          if (blocked) {
            return `Error: ${blocked}`;
          }
          const root = await ensureWorkspace(cfg.workspace);
          let timeout = cfg.timeoutSeconds;
          if (timeout_seconds && timeout_seconds > 0) {
            timeout = clampNumber(timeout_seconds, cfg.timeoutSeconds, 1, 3600);
          }
          return await runPowerShell(root, script, timeout);
        } catch (error) {
          return errorText(error);
        }
      },
    }),
  );

  return tools;
}
