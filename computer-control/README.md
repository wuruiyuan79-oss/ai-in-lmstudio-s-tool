# computer-control

面向 LM Studio 的 Windows 电脑控制 MCP 服务。它让本地模型可以截图、操作鼠标键盘、管理窗口，并通过独立的 Chrome/Edge 配置目录操作浏览器；也可以通过 CDP 接入已经以远程调试端口启动的 Chrome/Edge。

## 工具

| 类别 | 工具 |
| --- | --- |
| 系统 / 桌面（8） | `list_windows`、`activate_window`、`screenshot`、`mouse_move`、`mouse_click`、`mouse_scroll`、`type_text`、`press_key` |
| 浏览器（11） | `browser_attach`、`browser_pages`、`browser_open`、`browser_snapshot`、`browser_click`、`browser_fill`、`browser_select`、`browser_press`、`browser_back`、`browser_screenshot`、`browser_close` |
| 文件 / Shell（4） | `run_powershell`、`read_file`、`write_file`、`list_directory` |

`run_powershell`、`read_file`、`write_file`、`list_directory` 当前建议在使用时隐藏；配合 `workspace-guard` 时，文件和 Shell 由工作区插件提供。

## 要求

- Windows 10 / 11
- Python 3.11+（使用 Python 3.14 测试）
- 已安装 Chrome 或 Edge
- Windows PowerShell 5.1（系统自带）

## 安装

```powershell
cd computer-control
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

浏览器由 Playwright 通过系统 Chrome/Edge 通道启动，不需要下载 Playwright 自带的 Chromium。也可以使用下面的 CDP 接入功能连接到已经调试启动的浏览器。

## 添加到 LM Studio

编辑 `%USERPROFILE%\.lmstudio\mcp.json`，合并类似以下内容（路径按实际替换）：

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

`mcp.json.example` 提供了同样结构的模板文件。保存后在 LM Studio 聊天的 **Integrations** 面板启用 `computer-control`。如果使用 `workspace-guard`，保留 `COMPUTER_MCP_DISABLED_TOOLS`。

## 接入已经打开的浏览器（CDP）

普通方式启动的 Chrome/Edge 不能被接入；它必须监听远程调试端口。Chrome 136 及以上版本要求同时指定非默认的 `--user-data-dir`。

在 `computer-control` 目录运行：

```powershell
.\start-debug-browser.cmd -Browser Chrome -Port 9222
```

- `-Browser Chrome` 或 `-Browser Edge`
- `-Port` 默认为 `9222`
- `-ProfileDir` 可选；默认按浏览器分别使用 `%LOCALAPPDATA%\LMStudioMCP\debug-browser-profiles\Chrome` 或 `...\Edge`
- `-Headless` 可选，用于无界面测试

启动器会用一个独立的调试配置目录打开浏览器，不会影响日常浏览器。首次需要在这个调试配置中登录你希望模型使用的网站，然后打开目标标签页。

如果希望 Chrome 和 Edge 同时保持调试模式，建议 Chrome 使用 9222、Edge 使用 9223；接入 Edge 时调用 `browser_attach(cdp_url="http://127.0.0.1:9223")`。在桌面创建 Chrome/Edge 调试启动快捷方式的推荐步骤见根目录 [README](../README.md) 的“先启动浏览器，再让本地 AI 接管”一节。

接入流程：

1. 保持调试浏览器运行。
2. 在 LM Studio 中让模型调用 `browser_attach(cdp_url="http://127.0.0.1:9222")`。
3. 用 `browser_pages()` 查看标签页编号。
4. 用 `browser_attach(cdp_url="http://127.0.0.1:9222", page_index=N)` 切换标签页。
5. 使用 `browser_snapshot`、`browser_click`、`browser_fill` 等工具操作当前标签页。

接入模式下：

- `browser_open(url, new_tab=True)` 会在该调试浏览器中新建标签页。
- `browser_close()` 只断开 CDP 连接，不会关闭调试浏览器。
- 如果浏览器是普通方式启动的，或者没有开启远程调试端口，`browser_attach` 会连接失败。

> 远程调试端口提供完整的标签页、Cookie 和登录态控制能力。只在本机使用，用完后关闭调试浏览器，不要将端口暴露到网络。

## 环境变量

| 变量 | 作用 |
| --- | --- |
| `COMPUTER_MCP_DISABLED_TOOLS` | 逗号分隔的工具名；从工具列表隐藏指定工具。推荐值为 `run_powershell,read_file,write_file,list_directory`；不设置时全部工具可用。 |
| `COMPUTER_MCP_HEADLESS` | 设为 `1`/`true`/`yes` 时受控浏览器无界面运行。 |
| `COMPUTER_MCP_BROWSER_PROFILE` | 覆盖受控浏览器的配置目录，默认 `computer-control/browser-profile`。 |
| `COMPUTER_MCP_CDP_URL` | `browser_attach` 未传 `cdp_url` 时的默认 CDP 地址；默认 `http://127.0.0.1:9222`。 |
| `PYTHONUTF8` / `PYTHONIOENCODING` | 建议设为 `1` / `utf-8`，保证中文输出正常。 |

## 浏览器操作方式

1. `browser_open` 打开 URL（支持 `http(s)`、Windows 文件路径和 `file://`）。
2. `browser_snapshot` 读取页面并为交互元素编号。
3. 使用编号调用 `browser_click`、`browser_fill` 或 `browser_select`。
4. 页面变化后重新 `browser_snapshot`。
5. 结束时调用 `browser_close`。

这些操作同时适用于 `browser_open` 启动的受控浏览器和 `browser_attach` 接入的调试浏览器。受控浏览器使用独立持久化配置目录，不共用日常 Chrome 登录状态。浏览器仍然可以访问本地文件路径，不受 `workspace-guard` 工作区限制。

## 安全提示

- 桌面和浏览器工具操作的是整台电脑，请只对可信模型和提示授权。
- `run_powershell` 等工具拥有当前用户权限，不建议在不可信的模型会话中启用。
- 调试浏览器暴露了完整的标签页和登录态控制入口，请只在本机使用，并在完成后关闭；不要把远程调试端口暴露到网络。
- 需要硬隔离时，请使用 Windows Sandbox、虚拟机或独立 Windows 用户。
