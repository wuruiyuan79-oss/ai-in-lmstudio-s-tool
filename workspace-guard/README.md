# workspace-guard

让 LM Studio 中的本地模型只在指定工作区内读写文件、执行 PowerShell 的原生插件。它与 `computer-control` 分离：工作区限制由本插件自身实现，设置界面直接显示在 LM Studio 聊天右侧的 **Integrations** 面板中。

## 功能

- 原生插件配置界面（不使用独立 MCP 服务或独立配置文件）。
- 5 个工具：
  - `workspace_info`
  - `workspace_list_directory`
  - `workspace_read_file`
  - `workspace_write_file`
  - `workspace_run_powershell`
- 设置项：
  - 工作区路径（必须为绝对路径）
  - 只读模式
  - 允许 PowerShell
  - PowerShell 超时（秒）
- 文件工具拒绝工作区外的绝对路径、`..` 越界、符号链接和目录联接。
- 设置按聊天保存；每个聊天可以使用不同工作区。
- 模型没有修改插件设置的入口。

`workspace_run_powershell` 会扫描脚本并拒绝绝对路径、UNC/Provider 路径、环境变量路径、`..` 跳转、常见进程启动/动态代码调用等模式。但它是**工具层策略，不是操作系统级沙箱**；外部程序或刻意构造的脚本仍可能访问工作区外路径。需要严格边界时请关闭 PowerShell，或在 Windows Sandbox / 虚拟机 / 独立用户中运行 LM Studio。

## 安装

需要 LM Studio 0.4.x 的插件支持、已启用的开发插件功能，以及在终端中可用的 `lms` CLI。插件系统目前为 beta。

```powershell
cd workspace-guard
lms dev --install --yes
```

如果 `lms` 不在 PATH 中：

```powershell
& "$env:USERPROFILE\.lmstudio\bin\lms.exe" dev --install --yes
```

安装成功后，在 LM Studio 中：

1. 打开聊天，点击右侧栏顶部锤子图标 **Integrations**。
2. 打开 `local/workspace-guard` 开关。
3. 点击该行右侧的展开箭头。
4. 填写工作区路径，按需切换只读模式或允许 PowerShell。
5. 修改后按回车或点击空白处保存。

插件设置按聊天保存。默认的工作区路径示例为 `E:\LMStudio\workspace`，请按你的实际目录修改。

## 开发与重装

- 设置定义：`src/config.ts`
- 路径/SHELL 策略：`src/core.ts`
- 工具定义：`src/toolsProvider.ts`
- 插件入口：`src/index.ts`

修改源码后，在 `workspace-guard` 目录执行：

```powershell
lms dev --install --yes
```

`manifest.json` 中的 `owner` 当前是 `local`，安装后显示为 `local/workspace-guard`。如果要发布到 LM Studio Hub，请先改成自己的 Hub 用户名，再按 LM Studio 插件文档执行 `lms push`。
