# AI in LM Studio's Tool

面向 Windows 的 LM Studio 工具集。本仓库包含两个可独立安装、也可配合使用的组件：

| 组件 | 类型 | 主要能力 |
| --- | --- | --- |
| [`workspace-guard`](workspace-guard/) | LM Studio 原生插件 | 工作区受限的文件读写与 PowerShell 工具；工作区在 LM Studio 聊天右侧 **Integrations** 面板中配置 |
| [`computer-control`](computer-control/) | MCP 服务（Python） | 桌面控制、截图、鼠标键盘、浏览器自动化，以及通过 CDP 接入已有调试浏览器；可选的文件/Shell 工具 |

- `workspace-guard` 适合限制模型可以读写、执行命令的范围。
- `computer-control` 适合让模型操作桌面和浏览器。
- 两个组件可以同时使用；推荐由 `workspace-guard` 负责文件与 Shell，`computer-control` 负责桌面和浏览器。
- `computer-control` 的桌面和浏览器能力仍然可以操作整机，不受 `workspace-guard` 工作区限制。

本仓库不包含模型权重，也不是 LM Studio 官方项目。

## 简介

### workspace-guard 插件

一个 LM Studio 原生插件（TypeScript，基于 `@lmstudio/sdk` 插件 API），提供 5 个工具：

- `workspace_info`
- `workspace_list_directory`
- `workspace_read_file`
- `workspace_write_file`
- `workspace_run_powershell`

特点：

- 原生设置界面：在聊天的 **Integrations** 面板中启用并展开 `local/workspace-guard`，直接设置工作区路径、只读模式、是否允许 PowerShell 和 PowerShell 超时。
- 文件工具严格限制在工作区内，拒绝工作区外的绝对路径、`..` 越界、符号链接和目录联接。
- PowerShell 以工作区为当前目录运行，并拒绝绝对盘符路径、UNC/Provider 路径、环境变量路径、`..`、常见启动进程/动态代码调用等模式。
- 关闭 PowerShell 后可退化为只文件模式；打开只读模式后禁止写文件并禁用 Shell。
- 设置按聊天保存；每个聊天可以使用不同的工作区。
- 不会向模型暴露修改插件设置的入口，工作区由用户在 LM Studio 界面中修改。

> `workspace_run_powershell` 的路径筛选是工具层的最佳努力限制，**不是操作系统级沙箱**。外部程序或刻意构造的脚本仍可能访问工作区外路径；需要严格边界时请关闭 PowerShell，或配合 Windows Sandbox / 虚拟机 / 独立用户使用。

更详细说明见 [`workspace-guard/README.md`](workspace-guard/README.md)。

### computer-control MCP 服务

一个通过 stdio 连接的 Python MCP 服务，让 LM Studio 中的模型操作真实 Windows 桌面和浏览器。实现 23 个工具：

| 类别 | 工具 |
| --- | --- |
| 系统 / 桌面（8） | `list_windows`、`activate_window`、`screenshot`、`mouse_move`、`mouse_click`、`mouse_scroll`、`type_text`、`press_key` |
| 浏览器（11） | `browser_attach`、`browser_pages`、`browser_open`、`browser_snapshot`、`browser_click`、`browser_fill`、`browser_select`、`browser_press`、`browser_back`、`browser_screenshot`、`browser_close` |
| 文件 / Shell（4，默认建议隐藏） | `run_powershell`、`read_file`、`write_file`、`list_directory` |

特点：

- 桌面工具基于 `pyautogui` / `Pillow`，浏览器工具基于 Playwright 启动系统中已安装的 Chrome，找不到 Chrome 时回退 Edge。
- 除了启动独立的受控浏览器，还可以用 `browser_attach` 通过 CDP 接入已经以远程调试端口启动的 Chrome/Edge；`browser_pages` 可以列出这些标签页。普通方式启动、没有远程调试端口的浏览器不能直接接入。
- 受控浏览器使用独立持久化配置目录 `computer-control/browser-profile`，不共用日常 Chrome 配置；调试浏览器默认使用另一个独立配置目录。
- 文件/Shell 工具拥有当前 Windows 用户的权限；推荐在同时使用 `workspace-guard` 时通过 `COMPUTER_MCP_DISABLED_TOOLS` 隐藏这 4 个工具，避免绕过工作区限制。
- 可选：`COMPUTER_MCP_HEADLESS=1` 让受控浏览器无界面运行；`COMPUTER_MCP_BROWSER_PROFILE` 指定受控浏览器配置目录；`COMPUTER_MCP_CDP_URL` 指定 `browser_attach` 的默认 CDP 地址。
- 使用浏览器工具前，系统中需要有可用的 Chrome 或 Edge；不需要额外执行 `playwright install`。

> `computer-control` 的桌面和浏览器工具会操作整台电脑，且浏览器可以打开本地 `file://` 路径，因此不属于工作区边界。请只对可信的提示、模型和工具调用授权。

更详细说明见 [`computer-control/README.md`](computer-control/README.md)。

## 环境要求

- Windows 10 / 11（当前工具按 Windows 编写）
- LM Studio 0.4.x（使用 0.4.31 测试；插件 API 和 `lms dev` 目前为 beta）
- 安装 `workspace-guard`：需要 LM Studio 支持插件，并能运行 LM Studio 自带的 `lms` CLI
- 安装 `computer-control`：需要 Python 3.11 或更高版本（使用 Python 3.14 测试）
- 浏览器控制：已安装 Chrome 或 Edge
- 文件/命令与桌面工具：Windows PowerShell 5.1（系统自带）

## 目录结构

```text
ai-in-lmstudio-s-tool/
├── README.md
├── .gitignore
├── workspace-guard/
│   ├── manifest.json
│   ├── package.json
│   ├── tsconfig.json
│   ├── README.md
│   └── src/
│       ├── config.ts
│       ├── core.ts
│       ├── index.ts
│       └── toolsProvider.ts
└── computer-control/
    ├── computer_mcp.py
    ├── requirements.txt
    ├── mcp.json.example
    ├── start-debug-browser.ps1
    ├── start-debug-browser.cmd
    └── README.md
```

## 安装

以下命令以 Windows PowerShell 为例。先克隆仓库：

```powershell
git clone https://github.com/wuruiyuan79-oss/ai-in-lmstudio-s-tool.git
cd ai-in-lmstudio-s-tool
```

### 1. 安装 workspace-guard 插件

先在 LM Studio 的设置中确保插件/开发插件功能已启用（插件系统目前为 beta）。然后执行：

```powershell
cd workspace-guard
lms dev --install --yes
```

如果 `lms` 不在 PATH 中，可使用 LM Studio CLI 的完整路径，例如：

```powershell
& "$env:USERPROFILE\.lmstudio\bin\lms.exe" dev --install --yes
```

`lms dev --install` 会安装 Node 依赖并构建、安装插件（安装后显示为 `local/workspace-guard`）。安装时请保持 LM Studio 正在运行；如果命令提示插件功能未开启，请先在 LM Studio 中开启开发插件支持，再重试。

安装完成后，在 LM Studio 聊天中配置插件：

1. 打开任意聊天，点击右侧栏顶部的锤子图标 **Integrations**。
2. 找到 `local/workspace-guard`，打开右侧开关。
3. 点击该行右侧的展开箭头，设置：
   - **工作区路径**：你自己的绝对路径，例如 `C:\AIWorkspace`（默认示例为 `E:\LMStudio\workspace`，请按实际磁盘调整）
   - **只读模式**
   - **允许 PowerShell**
   - **PowerShell 超时（秒）**
4. 修改后按回车或点击空白处保存；下一次工具调用生效。下方 Tools 列表会显示 5 个工具，默认权限为每次确认（Ask）。

插件设置按聊天保存。如果希望每个聊天使用同一工作区，请在每个聊天中设置相同的路径。

关于本地开发和重新安装的细节见 [`workspace-guard/README.md`](workspace-guard/README.md)。

### 2. 安装 computer-control MCP 服务

在仓库根目录执行：

```powershell
cd computer-control
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

如果机器上没有 `python` 命令，可以使用 Windows 的 `py` launcher：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

浏览器工具使用系统中已安装的 Chrome 或 Edge，不需要额外安装 Playwright 浏览器。

接下来把服务加入 LM Studio 的 MCP 配置。编辑 `%USERPROFILE%\.lmstudio\mcp.json`（或使用 LM Studio 界面中的 mcp.json 编辑器），把下面这一项加入已有的 `mcpServers` 中；如果文件原本只有 `{}`，可以直接以它为基础：

```json
{
  "mcpServers": {
    "computer-control": {
      "command": "C:\\path\\to\\ai-in-lmstudio-s-tool\\computer-control\\.venv\\Scripts\\python.exe",
      "args": [
        "-u",
        "C:\\path\\to\\ai-in-lmstudio-s-tool\\computer-control\\computer_mcp.py"
      ],
      "env": {
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "COMPUTER_MCP_DISABLED_TOOLS": "run_powershell,read_file,write_file,list_directory"
      }
    }
  }
}
```

请把 `C:\path\to\ai-in-lmstudio-s-tool` 替换为实际克隆路径。`computer-control` 目录下也提供了模板文件 [`computer-control/mcp.json.example`](computer-control/mcp.json.example)。

说明：

- `COMPUTER_MCP_DISABLED_TOOLS` 隐藏 4 个无限制的文件/Shell 工具；同时使用 `workspace-guard` 时建议保留。
- 如果不使用 `workspace-guard`，并且确实需要 `computer-control` 自带的所有文件和命令工具，可以删除 `COMPUTER_MCP_DISABLED_TOOLS` 这一行；它们将拥有当前用户权限并且不受工作区限制。
- 保存后在 LM Studio 聊天中打开 **Integrations**，启用 `computer-control`。如果列表中没有，重启一次 LM Studio。
- 首次调用浏览器工具时，会在 `computer-control/browser-profile` 创建独立浏览器配置目录。

### 3. 先启动浏览器，再让本地 AI 接管（推荐）

这种方式适合需要保留登录态、先整理好标签页后再让模型操作的情况。推荐使用不同端口，使 Chrome 和 Edge 可以同时保持调试模式：

| 浏览器 | 调试端口 | 启动器命令 | 模型接入 |
| --- | --- | --- | --- |
| Chrome | 9222 | `start-debug-browser.cmd -Browser Chrome -Port 9222` | `browser_attach()`（默认 9222） |
| Edge | 9223 | `start-debug-browser.cmd -Browser Edge -Port 9223` | `browser_attach(cdp_url="http://127.0.0.1:9223")` |

如果一次只使用一个浏览器，也可以都用 9222。普通方式启动的 Chrome/Edge 没有监听远程调试端口，不能被模型接入；Chrome 136 及以上还要求 `--remote-debugging-port` 与非默认的 `--user-data-dir` 一起使用，启动器已经处理了这两点。

#### 3.1 启动调试浏览器

在 `computer-control` 目录执行：

```powershell
cd computer-control
.\start-debug-browser.cmd -Browser Chrome -Port 9222
# 或
.\start-debug-browser.cmd -Browser Edge -Port 9223
```

在打开的浏览器窗口中按需登录，然后打开要交给模型操作的标签页。调试配置目录独立于日常浏览器：

- Chrome：`%LOCALAPPDATA%\LMStudioMCP\debug-browser-profiles\Chrome`
- Edge：`%LOCALAPPDATA%\LMStudioMCP\debug-browser-profiles\Edge`

首次使用需要在调试窗口中登录；登录状态会在下次启动时保留。也可以用 `-ProfileDir` 指定其他目录。启动器默认端口是 9222；上面的 Edge 端口只是同时运行时的推荐值。

#### 3.2 让本地 AI 接管

先确认当前 LM Studio 聊天已启用 `computer-control`；如果刚更新过代码但看不到新工具，重启 LM Studio，或在 Integrations 中停用再启用该集成。然后让模型执行：

1. 接入浏览器。
   - Chrome：`browser_attach()` 或 `browser_attach(cdp_url="http://127.0.0.1:9222")`
   - Edge：`browser_attach(cdp_url="http://127.0.0.1:9223")`
2. 调用 `browser_pages()` 查看打开标签页的编号、标题和 URL。
3. 需要切换标签页时调用 `browser_attach(page_index=N)`；`page_index` 从 0 开始。
4. 之后继续使用 `browser_snapshot`、`browser_click`、`browser_fill`、`browser_open` 等工具操作当前标签页。

也可以直接对模型说：“接入我的调试浏览器，并列出标签页。”如果使用 Edge，请同时说明端口 9223。

接入模式下的 `browser_close` 只断开连接，不会关闭浏览器或标签页；要关闭浏览器请直接关闭调试窗口。

#### 3.3 在桌面创建启动调试浏览器的快捷方式（推荐）

如果经常使用，可以创建两个桌面快捷方式，分别启动 Chrome（9222）和 Edge（9223）。快捷方式应指向 `start-debug-browser.cmd`，不要直接指向浏览器 exe；直接指向 exe 不会带上远程调试参数。

**操作步骤：**

1. 打开 PowerShell。
2. 把下面 `$repo` 的值改为本仓库的实际路径。
3. 粘贴并运行脚本，桌面会生成两个快捷方式。
4. 双击快捷方式启动调试浏览器；首次打开后在其中登录目标网站。

```powershell
$repo = "C:\path\to\ai-in-lmstudio-s-tool"
$launcher = Join-Path $repo "computer-control\start-debug-browser.cmd"
$workdir = Split-Path $launcher
$desktop = [Environment]::GetFolderPath("Desktop")
$shell = New-Object -ComObject WScript.Shell

if (-not (Test-Path -LiteralPath $launcher)) {
    throw "找不到启动器：$launcher。请检查 $repo 是否指向仓库根目录。"
}

function Find-BrowserIcon([string[]]$candidates) {
    $candidates | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
}

$chromeIcon = Find-BrowserIcon @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
)
$edgeIcon = Find-BrowserIcon @(
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
    "$env:LOCALAPPDATA\Microsoft\Edge\Application\msedge.exe"
)

$items = @(
    @{ Name = "启动调试Chrome (AI接管 9222).lnk"; Browser = "Chrome"; Port = 9222; Icon = $chromeIcon },
    @{ Name = "启动调试Edge (AI接管 9223).lnk"; Browser = "Edge"; Port = 9223; Icon = $edgeIcon }
)

foreach ($item in $items) {
    $lnk = Join-Path $desktop $item.Name
    $sc = $shell.CreateShortcut($lnk)
    $sc.TargetPath = $launcher
    $sc.Arguments = "-Browser $($item.Browser) -Port $($item.Port)"
    $sc.WorkingDirectory = $workdir
    if ($item.Icon) { $sc.IconLocation = "$($item.Icon),0" }
    $sc.Description = "启动 AI 接管的调试浏览器（端口 $($item.Port)）"
    $sc.Save()
}
```

运行后桌面上应出现：

- `启动调试Chrome (AI接管 9222).lnk`
- `启动调试Edge (AI接管 9223).lnk`

双击快捷方式时可能会短暂出现一个命令行窗口用于启动浏览器，随后自动关闭。若快捷方式无效，检查 `$repo` 是否指向包含 `computer-control\start-debug-browser.cmd` 的仓库目录。

> 远程调试端口提供完整的浏览器控制入口。请保持在本地使用，不要把端口暴露到网络，用完后关闭调试浏览器。直接运行 `.ps1` 可能需要 `-ExecutionPolicy Bypass`，`.cmd` 启动器已代为处理。

### 4. 使用

在 LM Studio 聊天中启用需要的 Integrations 后，让模型使用对应工具即可。例如：

- 文件/命令：`workspace_list_directory`、`workspace_read_file`、`workspace_write_file`、`workspace_run_powershell`
- 桌面：`list_windows`、`screenshot`、`mouse_click`、`press_key`
- 浏览器（受控窗口）：`browser_open`、`browser_snapshot`，再用编号调用 `browser_click` / `browser_fill` / `browser_select`
- 浏览器（已有调试窗口）：`browser_attach`、`browser_pages`，再用同样的 snapshot 和编号工具

桌面和浏览器工具会操作真实鼠标、键盘、窗口和浏览器；执行前建议确认当前窗口，并优先使用小步骤操作。

## 权限与安全

1. 这两个工具都以当前 Windows 用户身份运行，**不是 Windows 安全沙箱**。
2. `workspace-guard` 的文件工具对工作区边界限制较严格；PowerShell 只是路径策略筛选。不要把它当作防止恶意代码逃逸的硬隔离。
3. `computer-control` 的浏览器、截图、鼠标键盘和窗口工具不属于工作区，能访问整台电脑，也可能通过 GUI 或本地文件打开工作区外的内容。
4. 需要更强隔离时，可以：
   - 关闭 `workspace-guard` 的 PowerShell 或使用只读模式；
   - 在不需要时停用 `computer-control`；
   - 在 Windows Sandbox、独立 Windows 用户、虚拟机或容器中运行 LM Studio。
5. 模型调用工具前默认需要在 LM Studio 中确认；高风险工具不要设置成“始终允许”。
6. 不要把 LM Studio 的本地 API 端口暴露到不可信网络。
7. 以 `--remote-debugging-port` 启动的浏览器提供完整的标签页和登录态控制能力。只在本机使用，用完后关闭调试浏览器，不要把调试端口暴露到网络。

## 常见问题

**`lms` 找不到？**

使用 LM Studio CLI 的完整路径，或重新打开终端后再试。Windows 上常见位置是 `%USERPROFILE%\.lmstudio\bin\lms.exe`，但如果移动过 LM Studio 数据目录，路径会不同。

**安装了插件但看不到 `local/workspace-guard`？**

保持 LM Studio 运行后重新执行安装命令；确认 LM Studio 版本支持插件，并已开启开发插件支持；必要时重启 LM Studio，再在聊天的 Integrations 中启用。

**插件设置在哪里？**

聊天右侧顶部的锤子图标 **Integrations** → 启用并展开 `local/workspace-guard`。打开开关后才会出现设置字段和 Tools 列表。

**插件设置是否影响其他聊天？**

不会。插件设置、工具启用状态按聊天保存；新聊天首次启用时使用默认字段值。

**改了工作区路径后，模型仍访问旧路径？**

保存设置后下一次工具调用才生效；确认修改的是当前聊天中的插件设置。

**`computer-control` 的 desktop 工具能工作，但浏览器报找不到 Chrome/Edge。**

安装 Chrome 或 Edge，重启 LM Studio 后再调用浏览器工具；也可以检查 `COMPUTER_MCP_BROWSER_PROFILE` 指向的目录是否可写。

**`browser_attach` 连接失败？**

确认已经通过 `start-debug-browser.cmd` 或 `start-debug-browser.ps1` 以调试端口启动浏览器，并且端口号与 `cdp_url` 一致。普通方式打开的 Chrome/Edge 不会监听调试端口；Chrome 136+ 还需要使用非默认的 `--user-data-dir`。

**PowerShell 读取工作区中的中文文件乱码？**

Windows PowerShell 5.1 的 `Get-Content` 默认按本地 ANSI 编码读取；工作区文件是 UTF-8 时使用 `Get-Content -Encoding UTF8`。

## 变更记录

- 2026-12-17：仓库加入 `workspace-guard` 原生插件和 `computer-control` MCP 服务，并补充简介与安装文档。
- 2026-12-17：新增 `browser_attach`、`browser_pages` 和调试浏览器启动器，可通过 CDP 接入以远程调试端口启动的 Chrome/Edge。
- 2026-12-17：补充“先启动浏览器，再让本地 AI 接管”的推荐流程，以及在桌面创建 Chrome/Edge 调试启动快捷方式的步骤。
