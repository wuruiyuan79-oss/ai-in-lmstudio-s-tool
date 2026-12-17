"""Local computer-control MCP server for LM Studio (Windows).

Exposes shell, file, screenshot, mouse, keyboard and window tools over the
Model Context Protocol stdio transport.  Run by LM Studio through mcp.json.
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import pyautogui
import pygetwindow
import pyperclip
from PIL import Image as PILImage
from PIL import ImageDraw, ImageGrab
from playwright.async_api import async_playwright

from mcp.server.mcpserver import MCPServer, Image
from mcp.types import TextContent

# The real desktop is the target.  Do not raise when the cursor is moved
# through a screen corner (PyAutoGUI's default fail-safe).
pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0.05

BASE_DIR = Path(__file__).resolve().parent
SCREENSHOT_DIR = BASE_DIR / "screenshots"
DEFAULT_CWD = Path.home()
MAX_OUTPUT_CHARS = 20_000

BROWSER_PROFILE_DIR = Path(
    os.environ.get("COMPUTER_MCP_BROWSER_PROFILE", str(BASE_DIR / "browser-profile"))
)
BROWSER_HEADLESS = os.environ.get("COMPUTER_MCP_HEADLESS", "").strip().lower() in {
    "1",
    "true",
    "yes",
}
BROWSER_CDP_URL = (
    os.environ.get("COMPUTER_MCP_CDP_URL", "http://127.0.0.1:9222").strip()
    or "http://127.0.0.1:9222"
)
_browser_lock: Optional[asyncio.Lock] = None
_playwright = None
_browser_context = None
_browser_page = None
_browser_mode: Optional[str] = None
_cdp_browser = None
_cdp_endpoint: Optional[str] = None

POWERSHELL = (
    r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    if Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe").exists()
    else "powershell.exe"
)

mcp = MCPServer(
    "computer-control",
    instructions=(
        "These tools control the user's real Windows computer. "
        "Use a screenshot before acting on the desktop when visual context is needed. "
        "Coordinates are pixels from the top-left of the primary screen. "
        "Actions execute immediately; prefer small, verifiable steps. "
        "Browser tools can launch a visible Chrome window with a dedicated profile, "
        "or attach to an already-running Chrome/Edge started with remote debugging. "
        "Use browser_attach to connect to an existing debug browser and browser_pages "
        "to list its tabs. An ordinary browser not started with --remote-debugging-port "
        "cannot be attached. Calling browser_close while attached detaches without "
        "killing the browser. "
        "Call browser_snapshot after navigation or actions and use the numbered "
        "element ids with browser_click / browser_fill / browser_select."
    ),
)


def _tool(fn):
    """Register a tool as unstructured text/image content for LM Studio."""
    return mcp.tool(structured_output=False)(fn)


def _resolve_path(value: str) -> Path:
    value = os.path.expandvars(os.path.expanduser(value.strip()))
    p = Path(value)
    if not p.is_absolute():
        p = DEFAULT_CWD / p
    return p.resolve()


def _clip(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n...[truncated; {len(text) - limit} more characters]"


def _decode(data: bytes) -> str:
    if not data:
        return ""
    return data.decode("utf-8", errors="replace")


@_tool
def run_powershell(
    script: str,
    working_directory: str = "",
    timeout_seconds: int = 120,
) -> str:
    """Run a PowerShell script on this Windows computer and return its output.

    Args:
        script: PowerShell code to execute. May contain multiple statements/lines.
        working_directory: Optional directory to start in; defaults to the user's home.
        timeout_seconds: Maximum run time (1-3600 seconds). Default 120.
    """
    if not script or not script.strip():
        return "Error: script is empty."
    timeout_seconds = max(1, min(int(timeout_seconds), 3600))
    try:
        cwd = _resolve_path(working_directory) if working_directory else DEFAULT_CWD
    except Exception as exc:  # noqa: BLE001
        return f"Error resolving working directory: {exc}"
    if not cwd.is_dir():
        return f"Error: working directory does not exist: {cwd}"

    header = (
        "$OutputEncoding = [Console]::OutputEncoding = "
        "New-Object System.Text.UTF8Encoding($false)\n"
        "$ProgressPreference = 'SilentlyContinue'\n"
    )
    full_script = header + script
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".ps1", delete=False, encoding="utf-8-sig"
        ) as tmp:
            tmp.write(full_script)
            tmp_path = tmp.name

        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            [
                POWERSHELL,
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                tmp_path,
            ],
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=flags,
        )
        try:
            stdout, stderr = proc.communicate(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                check=False,
            )
            try:
                stdout, stderr = proc.communicate(timeout=10)
            except Exception:  # noqa: BLE001
                stdout, stderr = b"", b""
            out = _decode(stdout)
            err = _decode(stderr)
            return _clip(
                f"Error: command timed out after {timeout_seconds}s.\n"
                f"stdout:\n{out}\nstderr:\n{err}"
            )

        out = _decode(stdout).rstrip()
        err = _decode(stderr).rstrip()
        parts = [f"exit_code: {proc.returncode}"]
        if out:
            parts.append(f"stdout:\n{out}")
        if err:
            parts.append(f"stderr:\n{err}")
        return _clip("\n".join(parts))
    except Exception as exc:  # noqa: BLE001
        return f"Error running PowerShell: {exc}"
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


@_tool
def read_file(path: str, max_chars: int = 20_000, offset: int = 0) -> str:
    """Read a text file from this computer.

    Args:
        path: File path (absolute, or relative to the user's home).
        max_chars: Maximum characters to return (default 20000).
        offset: Character offset to start reading from (default 0).
    """
    try:
        p = _resolve_path(path)
        if p.is_dir():
            return f"Error: {p} is a directory. Use list_directory."
        max_chars = max(1, min(int(max_chars), 200_000))
        offset = max(0, int(offset))
        with p.open("r", encoding="utf-8", errors="replace") as fh:
            if offset:
                fh.seek(offset)
            text = fh.read(max_chars + 1)
        truncated = len(text) > max_chars
        if truncated:
            text = text[:max_chars]
        header = f"file: {p}\noffset: {offset}\n"
        if truncated:
            header += "(more content exists; increase offset or max_chars)\n"
        return header + "\n" + text
    except Exception as exc:  # noqa: BLE001
        return f"Error reading file: {exc}"


@_tool
def write_file(path: str, content: str) -> str:
    """Write UTF-8 text to a file on this computer, creating parent folders."""
    try:
        p = _resolve_path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", encoding="utf-8", newline="") as fh:
            fh.write(content)
        return f"Wrote {len(content)} characters to {p}"
    except Exception as exc:  # noqa: BLE001
        return f"Error writing file: {exc}"


@_tool
def list_directory(path: str = "", limit: int = 200) -> str:
    """List files and folders in a directory on this computer.

    Args:
        path: Directory path; defaults to the user's home.
        limit: Maximum number of entries to show (default 200).
    """
    try:
        p = _resolve_path(path) if path else DEFAULT_CWD
        if not p.is_dir():
            return f"Error: not a directory: {p}"
        limit = max(1, min(int(limit), 1000))
        entries = sorted(p.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))
        lines = [f"{p} ({len(entries)} entries)"]
        for e in entries[:limit]:
            try:
                size = e.stat().st_size
            except OSError:
                size = -1
            if e.is_dir():
                lines.append(f"[DIR ] {e.name}")
            else:
                lines.append(f"[FILE] {e.name}  ({size} bytes)")
        if len(entries) > limit:
            lines.append(f"... ({len(entries) - limit} more entries)")
        return _clip("\n".join(lines))
    except Exception as exc:  # noqa: BLE001
        return f"Error listing directory: {exc}"


@_tool
def list_windows(limit: int = 40) -> str:
    """List visible top-level windows with titles and positions."""
    try:
        limit = max(1, min(int(limit), 200))
        active = None
        try:
            active = pygetwindow.getActiveWindow()
        except Exception:  # noqa: BLE001
            pass
        rows = []
        for win in pygetwindow.getAllWindows():
            title = (win.title or "").strip()
            if not title:
                continue
            try:
                visible = bool(getattr(win, "visible", True))
            except Exception:  # noqa: BLE001
                visible = True
            if not visible:
                continue
            marker = "*" if active is not None and win._hWnd == getattr(active, "_hWnd", None) else " "
            rows.append(
                f"{marker} {title}  [{win.left},{win.top} {win.width}x{win.height}]"
                + (" (minimized)" if getattr(win, "isMinimized", False) else "")
            )
            if len(rows) >= limit:
                break
        if not rows:
            return "No visible windows found."
        return _clip("\n".join(rows))
    except Exception as exc:  # noqa: BLE001
        return f"Error listing windows: {exc}"


@_tool
def activate_window(title_substring: str) -> str:
    """Bring a window whose title contains this text to the foreground."""
    if not title_substring.strip():
        return "Error: title_substring is empty."
    try:
        needle = title_substring.strip().lower()
        windows = [
            w
            for w in pygetwindow.getAllWindows()
            if (w.title or "").strip() and needle in w.title.lower()
        ]
        if not windows:
            return f"No window title contains: {title_substring!r}"
        exact = [w for w in windows if w.title.strip().lower() == needle]
        if len(exact) == 1:
            target = exact[0]
        elif len(windows) == 1:
            target = windows[0]
        else:
            titles = "\n".join(f"- {w.title}" for w in windows[:20])
            return f"Multiple windows match; be more specific:\n{titles}"
        if getattr(target, "isMinimized", False):
            target.restore()
        target.activate()
        time.sleep(0.3)
        return f"Activated: {target.title}"
    except Exception as exc:  # noqa: BLE001
        return f"Error activating window: {exc}"


def _screenshot_to_path(save_path: str, grid: bool) -> Path:
    img = ImageGrab.grab(all_screens=False)
    if grid:
        draw = ImageDraw.Draw(img)
        width, height = img.size
        for x in range(0, width, 100):
            draw.line([(x, 0), (x, height)], fill=(255, 80, 80), width=1)
            draw.text((x + 2, 2), str(x), fill=(255, 0, 0))
        for y in range(0, height, 100):
            draw.line([(0, y), (width, y)], fill=(255, 80, 80), width=1)
            draw.text((2, y + 2), str(y), fill=(255, 0, 0))
    if save_path.strip():
        path = _resolve_path(save_path)
        path.parent.mkdir(parents=True, exist_ok=True)
    else:
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        path = SCREENSHOT_DIR / datetime.now().strftime("screen_%Y%m%d_%H%M%S_%f.png")
    img.save(path, format="PNG")
    return path


@_tool
def screenshot(save_path: str = "", grid: bool = False) -> list[Image | TextContent]:
    """Capture the primary screen. Returns the image plus its saved path and cursor position.

    Args:
        save_path: Optional file path for the PNG. Defaults to the MCP screenshots folder.
        grid: Draw a 100-pixel coordinate grid and labels over the image.
    """
    try:
        path = _screenshot_to_path(save_path, bool(grid))
        with PILImage.open(path) as img:
            width, height = img.size
        x, y = pyautogui.position()
        text = (
            f"Screenshot saved to: {path}\n"
            f"screen: {width}x{height}; cursor: ({x}, {y}); "
            "coordinates are pixels from top-left."
        )
        return [TextContent(type="text", text=text), Image(path=str(path))]
    except Exception as exc:  # noqa: BLE001
        return [TextContent(type="text", text=f"Error taking screenshot: {exc}")]


@_tool
def mouse_move(x: int, y: int) -> str:
    """Move the mouse cursor to absolute screen coordinates (x, y)."""
    try:
        pyautogui.moveTo(int(x), int(y), duration=0.15)
        return f"Moved mouse to ({x}, {y})."
    except Exception as exc:  # noqa: BLE001
        return f"Error moving mouse: {exc}"


@_tool
def mouse_click(
    x: Optional[int] = None,
    y: Optional[int] = None,
    button: str = "left",
    clicks: int = 1,
) -> str:
    """Click the mouse. If x and y are given, move there first.

    Args:
        x: Optional x coordinate.
        y: Optional y coordinate.
        button: 'left', 'right', or 'middle'.
        clicks: Number of clicks (default 1).
    """
    try:
        if (x is None) != (y is None):
            return "Error: provide both x and y, or neither."
        if x is not None and y is not None:
            pyautogui.moveTo(int(x), int(y), duration=0.1)
        button = button.lower().strip()
        if button not in {"left", "right", "middle"}:
            return "Error: button must be left, right, or middle."
        clicks = max(1, min(int(clicks), 5))
        pyautogui.click(button=button, clicks=clicks, interval=0.08)
        return f"Clicked {button} {clicks}x at {pyautogui.position()}."
    except Exception as exc:  # noqa: BLE001
        return f"Error clicking mouse: {exc}"


@_tool
def mouse_scroll(clicks: int, x: Optional[int] = None, y: Optional[int] = None) -> str:
    """Scroll the mouse wheel. Positive scrolls up, negative scrolls down."""
    try:
        if (x is None) != (y is None):
            return "Error: provide both x and y, or neither."
        if x is not None and y is not None:
            pyautogui.moveTo(int(x), int(y), duration=0.1)
        pyautogui.scroll(int(clicks))
        return f"Scrolled {clicks} wheel clicks at {pyautogui.position()}."
    except Exception as exc:  # noqa: BLE001
        return f"Error scrolling: {exc}"


@_tool
def type_text(text: str) -> str:
    """Type text into the currently focused window (uses clipboard paste for Unicode)."""
    try:
        if not text:
            return "Error: text is empty."
        pyperclip.copy(text)
        time.sleep(0.1)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.2)
        return f"Typed {len(text)} characters into the focused window."
    except Exception as exc:  # noqa: BLE001
        return f"Error typing text: {exc}"


@_tool
def press_key(key: str) -> str:
    """Press a key or key combination, e.g. 'enter', 'esc', 'ctrl+s', 'alt+tab'."""
    try:
        if not key.strip():
            return "Error: key is empty."
        parts = [p.strip().lower() for p in key.split("+") if p.strip()]
        aliases = {
            "control": "ctrl",
            "return": "enter",
            "del": "delete",
            "escape": "esc",
            "cmd": "win",
            "command": "win",
            "windows": "win",
        }
        parts = [aliases.get(p, p) for p in parts]
        if len(parts) == 1:
            pyautogui.press(parts[0])
        else:
            pyautogui.hotkey(*parts)
        time.sleep(0.1)
        return f"Pressed: {'+'.join(parts)}"
    except Exception as exc:  # noqa: BLE001
        return f"Error pressing key: {exc}"


# ---------------------------------------------------------------------------
# Browser control (Chrome/Edge via Playwright, dedicated persistent profile)
# ---------------------------------------------------------------------------

_BROWSER_SNAPSHOT_JS = r"""
(args) => {
  const maxChars = args.maxChars;
  const maxElements = args.maxElements;
  document.querySelectorAll('[data-dsh-mcp-id]').forEach((el) => {
    el.removeAttribute('data-dsh-mcp-id');
  });
  const selector = [
    'a[href]', 'button', 'input:not([type="hidden"])', 'textarea', 'select',
    '[role="button"]', '[role="link"]', '[role="textbox"]', '[role="combobox"]',
    '[role="checkbox"]', '[role="radio"]', '[role="menuitem"]',
    '[contenteditable="true"]', '[onclick]'
  ].join(',');
  const candidates = Array.from(document.querySelectorAll(selector));
  const items = [];
  let nextId = 1;
  for (const el of candidates) {
    if (nextId > maxElements) break;
    if (el.getAttribute('aria-hidden') === 'true') continue;
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' ||
        style.visibility === 'collapse') continue;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) continue;
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    let role = el.getAttribute('role') || '';
    if (!role) {
      if (tag === 'a') role = 'link';
      else if (tag === 'button') role = 'button';
      else if (tag === 'textarea') role = 'textbox';
      else if (tag === 'select') role = 'combobox';
      else if (tag === 'input') {
        if (type === 'checkbox') role = 'checkbox';
        else if (type === 'radio') role = 'radio';
        else if (['submit', 'button', 'reset', 'image'].includes(type)) role = 'button';
        else role = 'textbox';
      } else if (el.isContentEditable) role = 'textbox';
    }
    let label = el.getAttribute('aria-label') || '';
    if (!label && el.labels && el.labels.length) {
      label = Array.from(el.labels).map((x) => x.innerText || '').join(' ');
    }
    if (!label) label = el.getAttribute('placeholder') || '';
    if (!label) label = el.getAttribute('title') || '';
    if (!label) label = (el.innerText || el.textContent || '').trim();
    if (!label) {
      const img = el.querySelector('img[alt]');
      if (img) label = img.getAttribute('alt') || '';
    }
    if (!label) label = el.getAttribute('name') || '';
    label = label.replace(/\s+/g, ' ').trim().slice(0, 160);
    const item = { id: nextId, tag, role, type, label };
    if (tag === 'a' && el.href) item.href = String(el.href).slice(0, 300);
    if (['input', 'textarea', 'select'].includes(tag)) {
      if (type === 'password') {
        item.value = '';
      } else if (tag === 'select') {
        item.value = el.value;
        item.options = Array.from(el.options).slice(0, 40)
          .map((o) => o.label || o.textContent || '');
      } else {
        item.value = String(el.value || '').slice(0, 300);
      }
      if (type === 'checkbox' || type === 'radio') item.checked = !!el.checked;
    }
    if (el.disabled || el.getAttribute('aria-disabled') === 'true') item.disabled = true;
    el.setAttribute('data-dsh-mcp-id', String(nextId));
    items.push(item);
    nextId += 1;
  }
  const body = document.body ? document.body.innerText : '';
  return {
    url: location.href,
    title: document.title,
    text: body.replace(/\n{3,}/g, '\n\n').slice(0, maxChars),
    items
  };
}
"""


async def _get_browser_lock() -> asyncio.Lock:
    global _browser_lock
    if _browser_lock is None:
        _browser_lock = asyncio.Lock()
    return _browser_lock


def _on_new_browser_page(page) -> None:
    global _browser_page
    _browser_page = page


async def _reset_browser() -> None:
    global _browser_context, _browser_page, _playwright
    global _browser_mode, _cdp_browser, _cdp_endpoint
    context = _browser_context
    pw = _playwright
    cdp_browser = _cdp_browser
    _browser_context = None
    _browser_page = None
    _playwright = None
    _browser_mode = None
    _cdp_browser = None
    _cdp_endpoint = None
    if cdp_browser is not None:
        # For a CDP-attached browser, close() disconnects the Playwright
        # connection; it does not close the user's browser. Do not close the
        # context, because that would close the user's tabs.
        try:
            await cdp_browser.close()
        except Exception:  # noqa: BLE001
            pass
    elif context is not None:
        try:
            await context.close()
        except Exception:  # noqa: BLE001
            pass
    if pw is not None:
        try:
            await pw.stop()
        except Exception:  # noqa: BLE001
            pass


async def _connect_cdp(endpoint: str):
    global _playwright, _browser_context, _browser_page
    global _browser_mode, _cdp_browser, _cdp_endpoint
    pw = await async_playwright().start()
    try:
        browser = await pw.chromium.connect_over_cdp(endpoint, timeout=15_000)
    except Exception:
        try:
            await pw.stop()
        except Exception:  # noqa: BLE001
            pass
        raise
    _playwright = pw
    _cdp_browser = browser
    _cdp_endpoint = endpoint
    _browser_mode = "attach"
    _browser_context = browser.contexts[0] if browser.contexts else None
    _browser_page = None
    return browser


async def _launch_browser():
    global _playwright, _browser_context, _browser_page
    global _browser_mode, _cdp_browser, _cdp_endpoint
    BROWSER_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    pw = await async_playwright().start()
    last_error = None
    context = None
    for channel in ("chrome", "msedge"):
        try:
            context = await pw.chromium.launch_persistent_context(
                user_data_dir=str(BROWSER_PROFILE_DIR),
                channel=channel,
                headless=BROWSER_HEADLESS,
                viewport=None,
                args=[] if BROWSER_HEADLESS else ["--start-maximized"],
            )
            break
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            context = None
    if context is None:
        try:
            await pw.stop()
        except Exception:  # noqa: BLE001
            pass
        raise RuntimeError(f"Could not launch Chrome or Edge: {last_error}")
    _playwright = pw
    _browser_context = context
    _browser_mode = "launch"
    _cdp_browser = None
    _cdp_endpoint = None
    context.on("page", _on_new_browser_page)
    page = context.pages[0] if context.pages else await context.new_page()
    page.set_default_timeout(10_000)
    _browser_page = page
    return page


async def _ensure_browser_page():
    global _browser_page
    mode = _browser_mode
    if _browser_context is not None:
        try:
            live = [page for page in _browser_context.pages if not page.is_closed()]
            if not live:
                _browser_page = await _browser_context.new_page()
            elif _browser_page is None or _browser_page.is_closed() or _browser_page not in live:
                _browser_page = live[-1]
            _browser_page.set_default_timeout(10_000)
            return _browser_page
        except Exception:  # noqa: BLE001
            await _reset_browser()
            if mode == "attach":
                raise RuntimeError(
                    "The attached browser is no longer available. "
                    "Call browser_attach again to reconnect."
                )
    if mode == "attach":
        raise RuntimeError(
            "No attached browser page is selected. "
            "Call browser_attach to select a page."
        )
    _browser_page = await _launch_browser()
    return _browser_page


def _current_page_pairs():
    """Return (context, page) pairs for the active controlled or attached browser."""
    if _browser_mode == "attach" and _cdp_browser is not None:
        pairs = []
        try:
            contexts = _cdp_browser.contexts
        except Exception:  # noqa: BLE001
            return pairs
        for context in contexts:
            for page in context.pages:
                if not page.is_closed():
                    pairs.append((context, page))
        return pairs
    if _browser_context is not None:
        return [
            (_browser_context, page)
            for page in _browser_context.pages
            if not page.is_closed()
        ]
    return []


def _set_current_browser_page(context, page) -> None:
    global _browser_context, _browser_page
    _browser_context = context
    _browser_page = page
    try:
        page.set_default_timeout(10_000)
    except Exception:  # noqa: BLE001
        pass


def _single_line(value: str, limit: int = 300) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


async def _describe_page(page) -> str:
    try:
        title = await asyncio.wait_for(page.title(), timeout=2.0)
    except Exception:  # noqa: BLE001
        title = ""
    title = _single_line(title, 160) or "(no title)"
    return f'"{title}" - {_single_line(page.url, 300)}'


async def _format_page_list(pairs, selected_page=None, limit: int = 100) -> str:
    lines = []
    for index, (_, page) in enumerate(pairs):
        if index >= limit:
            lines.append(f"... and {len(pairs) - limit} more page(s)")
            break
        marker = " (selected)" if page is selected_page else ""
        lines.append(f"[{index}] {await _describe_page(page)}{marker}")
    return "\n".join(lines)


def _normalize_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        raise ValueError("URL is empty.")
    if raw.lower().startswith("about:"):
        return raw
    if re.match(r"^[A-Za-z]:[\\/]", raw) or raw.startswith("\\\\"):
        return _resolve_path(raw).as_uri()
    if "://" not in raw:
        raw = "https://" + raw
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in {"http", "https", "file"}:
        raise ValueError("Only http, https, file and about URLs are supported.")
    return raw


def _normalize_cdp_url(value: str) -> str:
    raw = (value or "").strip() or BROWSER_CDP_URL
    if "://" not in raw:
        raw = "http://" + raw
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError("CDP URL must be http(s), e.g. http://127.0.0.1:9222")
    return raw.rstrip("/")


def _playwright_key(key: str) -> str:
    names = {
        "ctrl": "Control",
        "control": "Control",
        "shift": "Shift",
        "alt": "Alt",
        "meta": "Meta",
        "win": "Meta",
        "enter": "Enter",
        "return": "Enter",
        "esc": "Escape",
        "escape": "Escape",
        "tab": "Tab",
        "space": "Space",
        "backspace": "Backspace",
        "delete": "Delete",
        "del": "Delete",
        "up": "ArrowUp",
        "down": "ArrowDown",
        "left": "ArrowLeft",
        "right": "ArrowRight",
        "home": "Home",
        "end": "End",
        "pageup": "PageUp",
        "pagedown": "PageDown",
    }
    parts = [p.strip() for p in key.split("+") if p.strip()]
    return "+".join(names.get(p.lower(), p) for p in parts)


@_tool
async def browser_pages() -> str:
    """List open tabs in the current browser session.

    For an existing browser attached with browser_attach, the indexes shown here
    can be passed to browser_attach(cdp_url=..., page_index=N) to switch tabs.
    For a controlled browser, the (selected) marker shows the active tab.
    """
    async with await _get_browser_lock():
        if _browser_mode is None:
            return (
                "No browser session. Call browser_attach(...) for an existing "
                "debug browser, or browser_open(...) to launch a controlled browser."
            )
        pairs = _current_page_pairs()
        if not pairs:
            return "No open pages in the current browser."
        listing = await _format_page_list(pairs, selected_page=_browser_page)
        if _browser_mode == "attach":
            header = f"Attached browser at {_cdp_endpoint}: {len(pairs)} open page(s)."
            footer = (
                "Call browser_attach(cdp_url=..., page_index=N) to switch tabs, "
                "or call browser_close to detach without closing the browser."
            )
        else:
            header = f"Controlled browser: {len(pairs)} open page(s)."
            footer = "Use browser_open(url, new_tab=True) to open another tab."
        return f"{header}\n{listing}\n{footer}"


@_tool
async def browser_attach(cdp_url: str = "", page_index: int = 0) -> str:
    """Attach to an already-running Chrome/Edge debug browser via CDP.

    The browser must have been started with remote debugging enabled, for
    example with start-debug-browser.ps1. Chrome 136+ requires a non-default
    --user-data-dir when --remote-debugging-port is used. The default endpoint
    is the COMPUTER_MCP_CDP_URL environment variable or http://127.0.0.1:9222.
    page_index is a 0-based index from browser_pages. Calling browser_attach
    again with the same endpoint and a different page_index switches tabs; if
    already attached, omitting cdp_url reuses the current endpoint.
    """
    raw_url = (cdp_url or "").strip()
    async with await _get_browser_lock():
        try:
            if not raw_url and _browser_mode == "attach" and _cdp_endpoint:
                endpoint = _normalize_cdp_url(_cdp_endpoint)
            else:
                endpoint = _normalize_cdp_url(raw_url)
        except Exception as exc:  # noqa: BLE001
            return f"Error: {exc}"
        reuse = (
            _browser_mode == "attach"
            and _cdp_browser is not None
            and _cdp_endpoint == endpoint
            and _cdp_browser.is_connected()
        )
        if not reuse:
            await _reset_browser()
            try:
                await _connect_cdp(endpoint)
            except Exception as exc:  # noqa: BLE001
                await _reset_browser()
                return (
                    f"Error: could not connect to a remote debugging browser at {endpoint}: {exc}\n"
                    "Start Chrome/Edge with --remote-debugging-port and a non-default "
                    "--user-data-dir first. See computer-control/README.md."
                )
        pairs = _current_page_pairs()
        if not pairs:
            return (
                f"Connected to {endpoint}, but the browser has no open pages. "
                "Use browser_open(url) to open one in the attached browser."
            )
        if not (0 <= page_index < len(pairs)):
            listing = await _format_page_list(
                pairs, selected_page=_browser_page if reuse else None
            )
            if not reuse:
                await _reset_browser()
            return (
                f"Error: page_index {page_index} is out of range; "
                f"the browser has {len(pairs)} open page(s).\n{listing}"
            )
        context, page = pairs[page_index]
        _set_current_browser_page(context, page)
        listing = await _format_page_list(pairs, selected_page=page)
        return (
            f"Attached to {endpoint} ({len(pairs)} open page(s)).\n"
            f"{listing}\n"
            f"Selected page [{page_index}]. Call browser_snapshot to inspect it."
        )


@_tool
async def browser_open(url: str, new_tab: bool = False) -> str:
    """Open a URL in the active browser window.

    Use http(s) URLs, a Windows file path, or a file:// URL. The first call
    launches a visible Chrome window with a dedicated persistent profile unless
    browser_attach has connected to an existing debug browser. Set new_tab=True
    to open a new tab instead of reusing the selected tab.
    """
    global _browser_page
    try:
        target = _normalize_url(url)
    except Exception as exc:  # noqa: BLE001
        return f"Error: {exc}"
    async with await _get_browser_lock():
        try:
            page = await _ensure_browser_page()
            if new_tab:
                page = await _browser_context.new_page()
                _browser_page = page
            await page.goto(target, wait_until="domcontentloaded", timeout=30_000)
            try:
                await page.wait_for_load_state("load", timeout=5_000)
            except Exception:  # noqa: BLE001
                pass
            return f"Opened: {page.url}\nTitle: {await page.title()}"
        except Exception as exc:  # noqa: BLE001
            return f"Error opening URL: {exc}"


@_tool
async def browser_snapshot(max_text_chars: int = 3000, max_elements: int = 100) -> str:
    """Read the current browser page and number its interactive elements.

    Returns the URL, title, visible text, and a list like:
      [1] button "Submit"
      [2] textbox "Search" value=""
    Use those numbers with browser_click, browser_fill and browser_select.
    Take a fresh snapshot after the page changes.
    """
    max_text_chars = max(0, min(int(max_text_chars), 20_000))
    max_elements = max(1, min(int(max_elements), 300))
    async with await _get_browser_lock():
        try:
            page = await _ensure_browser_page()
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=5_000)
            except Exception:  # noqa: BLE001
                pass
            data = await page.evaluate(
                _BROWSER_SNAPSHOT_JS,
                {"maxChars": max_text_chars, "maxElements": max_elements},
            )
            lines = [
                f"URL: {data.get('url', page.url)}",
                f"Title: {data.get('title', '')}",
                "",
                "Visible text:",
                (data.get("text") or "").strip(),
                "",
                "Interactive elements:",
            ]
            items = data.get("items") or []
            if not items:
                lines.append("(none found)")
            for it in items:
                line = f"[{it.get('id')}] {it.get('role') or it.get('tag')}"
                if it.get("label"):
                    line += f" {it['label']!r}"
                if it.get("tag") == "input" and it.get("type"):
                    line += f" (type={it['type']})"
                if "value" in it and it.get("value") != "":
                    line += f" value={it['value']!r}"
                if "checked" in it:
                    line += f" checked={it['checked']}"
                if it.get("disabled"):
                    line += " (disabled)"
                if it.get("href"):
                    line += f" href={it['href']}"
                if it.get("options"):
                    line += f" options={it['options']}"
                lines.append(line)
            return _clip("\n".join(lines), 30_000)
        except Exception as exc:  # noqa: BLE001
            return f"Error taking browser snapshot: {exc}"


@_tool
async def browser_click(index: int) -> str:
    """Click interactive element [index] from the most recent browser_snapshot."""
    async with await _get_browser_lock():
        try:
            page = await _ensure_browser_page()
            locator = page.locator(f'[data-dsh-mcp-id="{int(index)}"]')
            if await locator.count() == 0:
                return (
                    f"Error: element [{index}] was not found on the current page. "
                    "Take a fresh browser_snapshot."
                )
            await locator.first.click(timeout=10_000)
            await asyncio.sleep(0.2)
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=3_000)
            except Exception:  # noqa: BLE001
                pass
            return f"Clicked element [{index}]. Take a new browser_snapshot to see the result."
        except Exception as exc:  # noqa: BLE001
            return f"Error clicking element [{index}]: {exc}"


@_tool
async def browser_fill(index: int, text: str) -> str:
    """Fill an input/textarea element [index] with text (replaces its content)."""
    async with await _get_browser_lock():
        try:
            page = await _ensure_browser_page()
            locator = page.locator(f'[data-dsh-mcp-id="{int(index)}"]')
            if await locator.count() == 0:
                return (
                    f"Error: element [{index}] was not found on the current page. "
                    "Take a fresh browser_snapshot."
                )
            await locator.first.fill(text, timeout=10_000)
            return f"Filled element [{index}] with {len(text)} characters."
        except Exception as exc:  # noqa: BLE001
            return f"Error filling element [{index}]: {exc}"


@_tool
async def browser_select(index: int, option: str) -> str:
    """Choose an option in a <select> element [index] by visible label or value."""
    async with await _get_browser_lock():
        try:
            page = await _ensure_browser_page()
            locator = page.locator(f'[data-dsh-mcp-id="{int(index)}"]')
            if await locator.count() == 0:
                return (
                    f"Error: element [{index}] was not found on the current page. "
                    "Take a fresh browser_snapshot."
                )
            try:
                await locator.first.select_option(label=option, timeout=10_000)
            except Exception:  # noqa: BLE001
                await locator.first.select_option(value=option, timeout=10_000)
            return f"Selected option {option!r} in element [{index}]."
        except Exception as exc:  # noqa: BLE001
            return f"Error selecting option in element [{index}]: {exc}"


@_tool
async def browser_press(key: str) -> str:
    """Press a key or combination in the active browser page (e.g. Enter, Tab, Control+L)."""
    async with await _get_browser_lock():
        try:
            page = await _ensure_browser_page()
            name = _playwright_key(key)
            if not name:
                return "Error: key is empty."
            await page.keyboard.press(name)
            await asyncio.sleep(0.2)
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=3_000)
            except Exception:  # noqa: BLE001
                pass
            return f"Pressed: {name}. Current URL: {page.url}"
        except Exception as exc:  # noqa: BLE001
            return f"Error pressing key: {exc}"


@_tool
async def browser_back() -> str:
    """Go back one page in the controlled browser's history."""
    async with await _get_browser_lock():
        try:
            page = await _ensure_browser_page()
            await page.go_back(wait_until="domcontentloaded", timeout=15_000)
            return f"Went back. Current URL: {page.url}"
        except Exception as exc:  # noqa: BLE001
            return f"Error going back: {exc}"


@_tool
async def browser_screenshot(full_page: bool = False) -> list[Image | TextContent]:
    """Capture the current browser page as an image and return it."""
    async with await _get_browser_lock():
        try:
            page = await _ensure_browser_page()
            SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
            path = SCREENSHOT_DIR / datetime.now().strftime("browser_%Y%m%d_%H%M%S_%f.png")
            await page.screenshot(path=str(path), full_page=bool(full_page))
            title = await page.title()
            text = f"Browser screenshot saved to: {path}\nURL: {page.url}\nTitle: {title}"
            return [TextContent(type="text", text=text), Image(path=str(path))]
        except Exception as exc:  # noqa: BLE001
            return [TextContent(type="text", text=f"Error taking browser screenshot: {exc}")]


@_tool
async def browser_close() -> str:
    """Close the controlled Chrome window or detach from an attached browser.

    Detaching from a CDP-attached browser leaves the browser and its tabs open.
    """
    async with await _get_browser_lock():
        mode = _browser_mode
        await _reset_browser()
        if mode == "attach":
            return "Detached from browser; the browser and its tabs were left open."
        if mode == "launch":
            return "Controlled browser closed."
        return "No browser session was open."


_DISABLED_TOOLS = {
    tool.strip()
    for tool in os.environ.get("COMPUTER_MCP_DISABLED_TOOLS", "").split(",")
    if tool.strip()
}
for _tool_name in _DISABLED_TOOLS:
    try:
        mcp.remove_tool(_tool_name)
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    mcp.run(transport="stdio")
