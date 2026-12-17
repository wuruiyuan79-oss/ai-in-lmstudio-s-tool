import { createConfigSchematics } from "@lmstudio/sdk";

/**
 * Per-chat settings shown in LM Studio's plugin configuration UI.
 * Each chat can point at its own workspace while all tools remain bound by
 * the user-controlled policy below.
 */
export const configSchematics = createConfigSchematics()
  .field(
    "workspace",
    "string",
    {
      displayName: "工作区路径",
      subtitle: "所有文件读写和命令执行都限制在这个目录内。",
      hint: "请输入绝对路径，例如 E:\\LMStudio\\workspace。",
      placeholder: "E:\\LMStudio\\workspace",
    },
    "E:\\LMStudio\\workspace",
  )
  .field(
    "read_only",
    "boolean",
    {
      displayName: "只读模式",
      subtitle: "开启后禁止写文件，并同时禁用 PowerShell。",
      hint: "适合只读取资料，不允许模型修改工作区内容。",
    },
    false,
  )
  .field(
    "allow_shell",
    "boolean",
    {
      displayName: "允许 PowerShell",
      subtitle: "关闭后只允许工作区内的文件读写。",
      hint: "PowerShell 受路径策略筛选，但不是操作系统级沙箱。",
    },
    true,
  )
  .field(
    "shell_timeout_seconds",
    "numeric",
    {
      displayName: "PowerShell 超时（秒）",
      subtitle: "超时后自动终止 PowerShell 进程。",
      hint: "范围 1–3600 秒。",
      int: true,
      min: 1,
      max: 3600,
    },
    120,
  )
  .build();
