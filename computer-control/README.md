# computer-control

面向 LM Studio 的 Windows 电脑控制 MCP 服务。它让本地模型可以截图、操作鼠标键盘、管理窗口，并通过独立的 Chrome/Edge 配置目录操作浏览器。

本组件的 `browser_*` 工具只控制由 `computer-control` 自己启动的独立浏览器窗口。若要接管用户提前启动并开启远程调试的 Chrome/Edge，请使用独立的 [`browser-takeover`](../browser-takeover/) MCP 服务。

## 工具

| 类别 | 工具 |
| --- | --- |
| 系统 / 桌面（8） | `list_windows`、`activate_window`、`screenshot`、`mouse_move`、`mouse_click`、`mouse_scroll`、`type_text`、`press_key` |
| 浏览器（9） | `browser_open`、`browser_snapshot`、`browser_click`、`browser_fill`、`browser_select`、`browser_press`、`browser_back`、`browser_screenshot`、`browser_close` |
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

浏览器由 Playwright 通过系统 Chrome/Edge 通道启动，不需要下载 Playwright 自带的 Chromium。这里的浏览器工具用于本组件启动的独立浏览器；预打开浏览器的接管在 `browser-takeover` 中实现。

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

## 环境变量

| 变量 | 作用 |
| --- | --- |
| `COMPUTER_MCP_DISABLED_TOOLS` | 逗号分隔的工具名；从工具列表隐藏指定工具。推荐值为 `run_powershell,read_file,write_file,list_directory`；不设置时全部工具可用。 |
| `COMPUTER_MCP_HEADLESS` | 设为 `1`/`true`/`yes` 时受控浏览器无界面运行。 |
| `COMPUTER_MCP_BROWSER_PROFILE` | 覆盖受控浏览器的配置目录，默认 `computer-control/browser-profile`。 |
| `PYTHONUTF8` / `PYTHONIOENCODING` | 建议设为 `1` / `utf-8`，保证中文输出正常。 |

## 浏览器操作方式

1. `browser_open` 打开 URL（支持 `http(s)`、Windows 文件路径和 `file://`）。
2. `browser_snapshot` 读取页面并为交互元素编号。
3. 使用编号调用 `browser_click`、`browser_fill` 或 `browser_select`。
4. 页面变化后重新 `browser_snapshot`。
5. 结束时调用 `browser_close`。

浏览器使用独立持久化配置目录，不共用日常 Chrome 登录状态。它仍然可以访问本地文件路径，不受 `workspace-guard` 工作区限制。

## 安全提示

- 桌面和浏览器工具操作的是整台电脑，请只对可信模型和提示授权。
- `run_powershell` 等工具拥有当前用户权限，不建议在不可信的模型会话中启用。
- 需要硬隔离时，请使用 Windows Sandbox、虚拟机或独立 Windows 用户。
