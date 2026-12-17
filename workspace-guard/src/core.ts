import { promises as fs } from "node:fs";
import * as path from "node:path";

/**
 * Pure policy helpers for the workspace guard.
 * These are kept separate from the LM Studio tool definitions so they can be
 * tested independently.
 */

const WINDOWS = process.platform === "win32";

function normalized(p: string): string {
  const resolved = path.resolve(p);
  return WINDOWS ? resolved.toLowerCase() : resolved;
}

/** True if candidate is the root itself or a descendant of root. */
export function isPathInside(root: string, candidate: string): boolean {
  const r = normalized(root);
  const c = normalized(candidate);
  const prefix = r.endsWith(path.sep) ? r : r + path.sep;
  return c === r || c.startsWith(prefix);
}

/**
 * Validate and canonicalize the configured workspace root.
 */
export async function ensureWorkspace(raw: string): Promise<string> {
  let value = String(raw ?? "").trim();
  if (!value) {
    throw new Error("工作区路径为空，请先在插件设置中填写绝对路径。");
  }
  if (
    (value.startsWith('"') && value.endsWith('"')) ||
    (value.startsWith("'") && value.endsWith("'"))
  ) {
    value = value.slice(1, -1).trim();
  }
  if (!path.isAbsolute(value)) {
    throw new Error(`工作区路径必须是绝对路径：${raw}`);
  }
  const absolute = path.resolve(value);
  await fs.mkdir(absolute, { recursive: true });
  const root = await fs.realpath(absolute);
  const stat = await fs.stat(root);
  if (!stat.isDirectory()) {
    throw new Error(`工作区路径不是目录：${root}`);
  }
  return root;
}

async function lstatIfExists(target: string) {
  try {
    return await fs.lstat(target);
  } catch (error) {
    if ((error as { code?: string }).code === "ENOENT") {
      return null;
    }
    throw error;
  }
}

/**
 * Resolve userPath relative to root (or as an absolute path), then enforce:
 * - lexical containment;
 * - no symlink/junction in any existing path component;
 * - the nearest existing ancestor's real path remains inside the workspace.
 *
 * Returns the path in a form suitable for file operations.
 */
export async function resolveInside(
  root: string,
  userPath: string,
  allowRoot = false,
): Promise<string> {
  let value = String(userPath ?? "").trim();
  if (!value) {
    if (allowRoot) {
      return root;
    }
    throw new Error("文件路径不能为空。");
  }
  if (
    (value.startsWith('"') && value.endsWith('"')) ||
    (value.startsWith("'") && value.endsWith("'"))
  ) {
    value = value.slice(1, -1).trim();
  }

  const candidate = path.resolve(root, value);
  if (!isPathInside(root, candidate)) {
    throw new Error(`路径不在工作区内：${value}`);
  }

  const relative = path.relative(root, candidate);
  if (!relative) {
    if (allowRoot) {
      return root;
    }
    throw new Error("这里需要文件路径，不能使用工作区根目录。");
  }
  if (relative === ".." || relative.startsWith(`..${path.sep}`) || path.isAbsolute(relative)) {
    throw new Error(`路径不在工作区内：${value}`);
  }

  let probe = root;
  let existingProbe: string | null = root;
  for (const segment of relative.split(path.sep)) {
    if (!segment) {
      continue;
    }
    probe = path.join(probe, segment);
    const stat = await lstatIfExists(probe);
    if (!stat) {
      existingProbe = null;
      break;
    }
    if (stat.isSymbolicLink()) {
      throw new Error(`路径包含符号链接或目录联接，已拒绝：${value}`);
    }
    existingProbe = probe;
  }

  if (existingProbe) {
    const real = await fs.realpath(existingProbe);
    if (!isPathInside(root, real)) {
      throw new Error(`路径解析后不在工作区内：${value}`);
    }
  }
  return candidate;
}

const SHELL_RULES: Array<[RegExp, string]> = [
  [/(?<![\w])[a-z]:[\\/]/i, "不允许绝对盘符路径，请使用工作区内的相对路径"],
  [/\\\\[a-z0-9_.-]+\\/i, "不允许 UNC 路径"],
  [/(?<![A-Za-z0-9_.:\\])\\(?=[A-Za-z0-9_.-])/, "不允许以根路径开头的路径"],
  [/(?<![A-Za-z0-9_:/.\\])\/(?=[A-Za-z0-9_.-])/, "不允许以根路径开头的路径"],
  [
    /\b(?:HKLM|HKCU|HKCR|HKU|Registry|Cert|Env|Function|Alias|Variable|WSMan):/i,
    "不允许 PowerShell Provider 路径",
  ],
  [
    /\$env:|\$\{env:|\$HOME\b|\$\{HOME\}|\$USERPROFILE\b|\$\{USERPROFILE\}|\$APPDATA\b|\$\{APPDATA\}|\$LOCALAPPDATA\b|\$HOMEDRIVE\b|\$HOMEPATH\b|\$TEMP\b|\$TMP\b|%[A-Za-z_][A-Za-z0-9_]*%/i,
    "不允许环境变量或用户主目录路径",
  ],
  [/(?<![\w.])\.\.(?![\w.])/, "不允许使用 '..' 跳出目录"],
  [/(?<![\w])~(?:[\\/]|$)/, "不允许使用主目录简写 '~'"],
  [
    /\b(?:Start-Process|Invoke-Expression|Invoke-Item|New-Object|Add-Type|cmd|powershell|pwsh|wsl|bash|mshta|rundll32|reg|schtasks|wmic|bitsadmin|cscript|wscript)\b/i,
    "不允许启动进程或执行动态代码的命令",
  ],
  [
    /\[\s*(?:System\.)?(?:IO|Diagnostics|Reflection|Environment|Runtime)\b/i,
    "不允许使用 .NET 文件/进程 API",
  ],
];

/**
 * Best-effort PowerShell path-policy screen. Returns an error string when
 * blocked, or null when the script may proceed. This is not an OS sandbox.
 */
export function checkShellPolicy(script: string): string | null {
  for (const [pattern, message] of SHELL_RULES) {
    const match = pattern.exec(script);
    if (match) {
      return `shell policy blocked ${JSON.stringify(match[0])}: ${message}`;
    }
  }
  return null;
}

export function clipText(text: string, limit = 20_000): string {
  if (text.length <= limit) {
    return text;
  }
  return `${text.slice(0, limit)}\n...[truncated; ${text.length - limit} more characters]`;
}
