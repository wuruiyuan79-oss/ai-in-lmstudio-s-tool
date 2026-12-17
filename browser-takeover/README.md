# browser-takeover

一个独立的 LM Studio MCP 服务，用于接管用户**已经提前启动并开启远程调试**的 Chrome 或 Edge 浏览器。

它不是 `computer-control` 的一部分，也不启动浏览器；它只负责通过 CDP 接入预先打开的浏览器，并提供页面操作工具。`computer-control` 中原有的浏览器控制组件仍保留，用于控制由 `computer-control` 自己启动的独立浏览器。

本服务用于解决上一版本中本地 AI 无法获知 Edge 调试端口（9223）的问题：固定端口映射写入 MCP `instructions` 和工具描述，`browser_takeover_attach` 通过 `browser` 名称选择浏览器，`browser_takeover_ports` 可查询两个端点。相对上一版本的完整改动见根目录 [README](../README.md) 的“版本更新”一节。

## 固定调试端口

| 浏览器 | 调试端口 | CDP 地址 |
| --- | --- | --- |
| Chrome | 9222 | `http://127.0.0.1:9222` |
| Edge | 9223 | `http://127.0.0.1:9223` |

这两个端口写在以下三个地方，因此模型在对话开始时就能知道：

1. MCP 服务器的 `instructions` 字段；
2. `browser_takeover_ports` 和 `browser_takeover_attach` 的工具描述；
3. 工具运行结果和错误信息中。

此外，`browser_takeover_attach` 接受 `browser="chrome"|"edge"`，内部使用固定端口映射；模型即使不手动填写端口，也能接入正确的浏览器。`browser_takeover_ports` 可用来检查两个端点是否已经开启。

## 工具

| 工具 | 说明 |
| --- | --- |
| `browser_takeover_ports` | 列出 Chrome 9222 / Edge 9223 的调试端点及可达状态 |
| `browser_takeover_attach` | `browser: "chrome"` 或 `"edge"`, `page_index?: int=0`；接入预打开浏览器并选择标签页 |
| `browser_takeover_pages` | 列出当前已接入浏览器的标签页和编号 |
| `browser_takeover_open` | 在已接入浏览器中打开 URL，或新建标签页 |
| `browser_takeover_snapshot` | 读取当前页面文本并为可交互元素编号 |
| `browser_takeover_click` | 点击 snapshot 编号对应的元素 |
| `browser_takeover_fill` | 填写输入框/文本域 |
| `browser_takeover_select` | 选择下拉框选项 |
| `browser_takeover_press` | 按键或组合键 |
| `browser_takeover_back` | 后退 |
| `browser_takeover_screenshot` | 截取当前页面并返回图像 |
| `browser_takeover_detach` | 断开 CDP 连接，**不会关闭浏览器** |

切换标签页：再次调用 `browser_takeover_attach(browser=..., page_index=N)`。

切换浏览器：调用 `browser_takeover_attach(browser="edge")` 或 `browser="chrome"`；旧浏览器的连接会断开，但浏览器窗口保持打开。

## 要求

- Windows 10 / 11
- Python 3.11+（使用 Python 3.14 测试）
- 已安装 Chrome 或 Edge
- LM Studio 支持 MCP

## 安装

```powershell
cd browser-takeover
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

把下面这一项加入 `%USERPROFILE%\.lmstudio\mcp.json` 的 `mcpServers` 中（把路径替换为实际路径）：

```json
{
  "browser-takeover": {
    "command": "C:\\path\\to\\ai-in-lmstudio-s-tool\\browser-takeover\\.venv\\Scripts\\python.exe",
    "args": [
      "-u",
      "C:\\path\\to\\ai-in-lmstudio-s-tool\\browser-takeover\\browser_takeover_mcp.py"
    ],
    "env": {
      "PYTHONUTF8": "1",
      "PYTHONIOENCODING": "utf-8"
    }
  }
}
```

[`mcp.json.example`](mcp.json.example) 提供了完整模板。保存后重启 LM Studio，并在聊天的 **Integrations** 中启用 `browser-takeover`。

## 启动调试浏览器

本目录自带两个脚本：

- `start-debug-browser.ps1`
- `start-debug-browser.cmd`（PowerShell 执行策略受限时使用）

不传 `-Port` 时，默认端口为：

- Chrome：`9222`
- Edge：`9223`

```powershell
.\start-debug-browser.cmd -Browser Chrome
.\start-debug-browser.cmd -Browser Edge
```

也可以显式指定端口：

```powershell
.\start-debug-browser.cmd -Browser Chrome -Port 9222
.\start-debug-browser.cmd -Browser Edge -Port 9223
```

常用参数：

- `-ProfileDir`：自定义独立的调试配置目录
- `-Headless`：无界面运行，适合测试

默认调试配置目录：

- Chrome：`%LOCALAPPDATA%\LMStudioMCP\debug-browser-profiles\Chrome`
- Edge：`%LOCALAPPDATA%\LMStudioMCP\debug-browser-profiles\Edge`

启动后在该窗口里登录目标网站并打开需要托管的标签页。首次需要登录，登录状态会在下次启动时保留。

## 在 LM Studio 中使用

确认当前聊天已启用 `browser-takeover`。然后让模型：

1. 调用 `browser_takeover_attach(browser="chrome")` 或 `browser="edge"`；
2. 如需查看或切换标签页，调用 `browser_takeover_pages()`，再次调用 `browser_takeover_attach(browser=..., page_index=N)`；
3. 使用 `browser_takeover_snapshot`、`browser_takeover_click` 等工具操作页面。

也可以直接用自然语言让模型接管，例如：

> “接入我的 Edge 调试浏览器，列出标签页。”

## 桌面快捷方式

推荐为 Chrome（9222）和 Edge（9223）各创建一个桌面快捷方式，指向本目录的 `start-debug-browser.cmd`。完整步骤和 PowerShell 创建脚本见根目录 [README](../README.md) 的“先启动浏览器，再让本地 AI 接管”一节。

快捷方式参数：

| 快捷方式 | 浏览器 | 参数 |
| --- | --- | --- |
| Chrome | Chrome | `-Browser Chrome -Port 9222` |
| Edge | Edge | `-Browser Edge -Port 9223` |

## 安全

- 调试浏览器使用完整的用户浏览器环境，能访问已登录的网站、Cookie 和本地 `file://` 路径；请只对可信模型授权。
- 远程调试端口提供完整的浏览器控制入口，只应在本地使用，用完后关闭调试浏览器，不要将端口暴露到网络。
- 该服务没有文件、Shell、桌面控制或其他系统工具，只提供已打开浏览器的 CDP 控制。
- `browser_takeover_detach` 只断开连接，不会关闭浏览器；模型可以重新接入。
