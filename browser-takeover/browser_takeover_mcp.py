"""Pre-opened browser takeover MCP server for LM Studio (Windows).

This server attaches to Chrome or Edge browser instances that the user has
already started with remote debugging enabled. It does not launch browsers and
does not expose desktop/file/shell tools.
"""

from __future__ import annotations

import asyncio
import json
import re
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from mcp.server.mcpserver import Image, MCPServer
from mcp.types import TextContent
from playwright.async_api import async_playwright

BASE_DIR = Path(__file__).resolve().parent
SCREENSHOT_DIR = BASE_DIR / "screenshots"

# These fixed endpoints are also written into the tool descriptions and into the
# MCP server instructions so the model knows them at the start of a chat.
BROWSER_ENDPOINTS = {
    "chrome": "http://127.0.0.1:9222",
    "edge": "http://127.0.0.1:9223",
}
BROWSER_LABELS = {"chrome": "Chrome", "edge": "Edge"}

_browser_lock: asyncio.Lock | None = None
_playwright = None
_cdp_browser = None
_browser_context = None
_browser_page = None
_browser_name: str | None = None

mcp = MCPServer(
    "browser-takeover",
    instructions=(
        "This service controls browsers that the user already opened with remote debugging. "
        "Fixed debug endpoints: Chrome = http://127.0.0.1:9222, Edge = http://127.0.0.1:9223. "
        "Use browser_takeover_ports to check those endpoints and "
        "browser_takeover_attach(browser=\"chrome\" or \"edge\", page_index=N) to select a tab. "
        "Ordinary Chrome/Edge windows that were not started with --remote-debugging-port "
        "cannot be attached. "
        "browser_takeover_detach only disconnects; it leaves the user's browser open. "
        "computer-control's browser_* tools control a separate browser launched by "
        "computer-control; use browser_takeover_* tools for pre-opened browsers."
    ),
)


def _tool(fn):
    """Register a tool as unstructured text/image content for LM Studio."""
    return mcp.tool(structured_output=False)(fn)


def _clip(text: str, limit: int = 20_000) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n...[truncated; {len(text) - limit} more characters]"


def _resolve_path(value: str) -> Path:
    raw = value.strip()
    if not raw:
        raise ValueError("Path is empty.")
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = Path.home() / p
    return p.resolve()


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


async def _get_browser_lock() -> asyncio.Lock:
    global _browser_lock
    if _browser_lock is None:
        _browser_lock = asyncio.Lock()
    return _browser_lock


async def _detach_browser() -> None:
    global _playwright, _cdp_browser, _browser_context, _browser_page, _browser_name
    browser = _cdp_browser
    pw = _playwright
    _playwright = None
    _cdp_browser = None
    _browser_context = None
    _browser_page = None
    _browser_name = None
    if browser is not None:
        # For a CDP-attached browser, close() disconnects this Playwright
        # connection without closing the user's browser.
        try:
            await browser.close()
        except Exception:  # noqa: BLE001
            pass
    if pw is not None:
        try:
            await pw.stop()
        except Exception:  # noqa: BLE001
            pass


async def _connect_browser(browser_name: str):
    global _playwright, _cdp_browser, _browser_context, _browser_page, _browser_name
    endpoint = BROWSER_ENDPOINTS[browser_name]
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
    _browser_name = browser_name
    _browser_context = browser.contexts[0] if browser.contexts else None
    _browser_page = None
    return browser


def _current_page_pairs():
    if _cdp_browser is None:
        return []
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


def _set_current_page(context, page) -> None:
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


async def _ensure_page():
    global _browser_context, _browser_page
    if _cdp_browser is None or not _cdp_browser.is_connected():
        await _detach_browser()
        raise RuntimeError(
            'No pre-opened browser is attached. Call '
            'browser_takeover_attach(browser="chrome" or "edge") first.'
        )
    try:
        if _browser_context is None:
            contexts = _cdp_browser.contexts
            if not contexts:
                raise RuntimeError("The attached browser has no browser context.")
            _browser_context = contexts[0]
        live = [page for page in _browser_context.pages if not page.is_closed()]
        if not live:
            _browser_page = await _browser_context.new_page()
        elif _browser_page is None or _browser_page.is_closed() or _browser_page not in live:
            _browser_page = live[-1]
        _browser_page.set_default_timeout(10_000)
        return _browser_page
    except Exception as exc:  # noqa: BLE001
        await _detach_browser()
        raise RuntimeError(
            "The attached browser is no longer available. "
            "Call browser_takeover_attach again to reconnect. "
            f"({exc})"
        ) from exc


def _endpoint_status(endpoint: str) -> tuple[bool, str]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"{endpoint}/json/version", timeout=1.5) as response:
            data = json.loads(response.read(4096).decode("utf-8", errors="replace"))
        return True, str(data.get("Browser") or "")
    except Exception:  # noqa: BLE001
        return False, ""


async def _endpoint_statuses() -> dict[str, tuple[bool, str]]:
    results = await asyncio.gather(
        *(asyncio.to_thread(_endpoint_status, endpoint) for endpoint in BROWSER_ENDPOINTS.values())
    )
    return dict(zip(BROWSER_ENDPOINTS.keys(), results))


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


@_tool
async def browser_takeover_ports() -> str:
    """Return the fixed debug ports used by browser-takeover.

    Chrome is expected at http://127.0.0.1:9222 and Edge at
    http://127.0.0.1:9223. This tool checks whether each endpoint responds.
    """
    async with await _get_browser_lock():
        statuses = await _endpoint_statuses()
        lines = ["Pre-opened debug browser endpoints:"]
        for key in ("chrome", "edge"):
            reachable, browser_name = statuses[key]
            status = "reachable" if reachable else "not reachable"
            if reachable and browser_name:
                status += f" ({browser_name})"
            lines.append(f"- {BROWSER_LABELS[key]}: {BROWSER_ENDPOINTS[key]} - {status}")
        if _browser_name:
            lines.append(
                f"Current attached browser: {BROWSER_LABELS[_browser_name]} "
                f"at {BROWSER_ENDPOINTS[_browser_name]}"
            )
        else:
            lines.append("Current attached browser: none")
        lines.append(
            "Use browser_takeover_attach(browser=\"chrome\" or \"edge\", page_index=N) "
            "to select a tab."
        )
        return "\n".join(lines)


@_tool
async def browser_takeover_attach(
    browser: Literal["chrome", "edge"],
    page_index: int = 0,
) -> str:
    """Attach to a pre-opened Chrome or Edge debug browser.

    Chrome debug endpoint: http://127.0.0.1:9222
    Edge debug endpoint:   http://127.0.0.1:9223

    The browser must already be running with remote debugging enabled and a
    non-default --user-data-dir (Chrome 136+). page_index is the 0-based tab
    index shown by browser_takeover_pages or by a previous attach result.
    Call this tool again with the same browser and another page_index to switch
    tabs. It only disconnects from the previous browser if you switch browsers.
    """
    browser_key = str(browser).lower()
    if browser_key not in BROWSER_ENDPOINTS:
        return 'Error: browser must be "chrome" or "edge".'
    async with await _get_browser_lock():
        reuse = (
            _cdp_browser is not None
            and _browser_name == browser_key
            and _cdp_browser.is_connected()
        )
        if not reuse:
            await _detach_browser()
            try:
                await _connect_browser(browser_key)
            except Exception as exc:  # noqa: BLE001
                await _detach_browser()
                return (
                    f"Error: could not connect to the {BROWSER_LABELS[browser_key]} "
                    f"debug endpoint at {BROWSER_ENDPOINTS[browser_key]}: {exc}\n"
                    "Start that browser with remote debugging (Chrome 9222 / Edge 9223) "
                    "first. An ordinary Chrome/Edge window cannot be attached."
                )
        pairs = _current_page_pairs()
        if not pairs:
            return (
                f"Connected to {BROWSER_LABELS[browser_key]} at "
                f"{BROWSER_ENDPOINTS[browser_key]}, but it has no open pages. "
                "Open a tab there, then call browser_takeover_attach again."
            )
        if not (0 <= page_index < len(pairs)):
            listing = await _format_page_list(
                pairs, selected_page=_browser_page if reuse else None
            )
            if not reuse:
                await _detach_browser()
            return (
                f"Error: page_index {page_index} is out of range; the "
                f"{BROWSER_LABELS[browser_key]} debug browser has {len(pairs)} "
                f"open page(s).\n{listing}"
            )
        context, page = pairs[page_index]
        _set_current_page(context, page)
        listing = await _format_page_list(pairs, selected_page=page)
        return (
            f"Attached to {BROWSER_LABELS[browser_key]} at "
            f"{BROWSER_ENDPOINTS[browser_key]} ({len(pairs)} open page(s)).\n"
            f"{listing}\n"
            f"Selected page [{page_index}]. Call browser_takeover_snapshot "
            "to inspect it."
        )


@_tool
async def browser_takeover_pages() -> str:
    """List open tabs in the currently attached pre-opened browser."""
    async with await _get_browser_lock():
        if _browser_name is None:
            return (
                "No pre-opened browser is attached. Call browser_takeover_attach"
                '(browser="chrome" or "edge") first.'
            )
        pairs = _current_page_pairs()
        if not pairs:
            return "The attached browser has no open pages."
        listing = await _format_page_list(pairs, selected_page=_browser_page)
        return (
            f"{BROWSER_LABELS[_browser_name]} at {BROWSER_ENDPOINTS[_browser_name]}: "
            f"{len(pairs)} open page(s).\n{listing}\n"
            "Call browser_takeover_attach(browser=..., page_index=N) to switch tabs."
        )


@_tool
async def browser_takeover_open(url: str, new_tab: bool = False) -> str:
    """Open a URL in the currently attached pre-opened browser.

    Set new_tab=True to open a new tab in that browser instead of navigating the
    selected tab. Use http(s) URLs, a Windows file path, a file:// URL, or about:.
    """
    global _browser_page
    try:
        target = _normalize_url(url)
    except Exception as exc:  # noqa: BLE001
        return f"Error: {exc}"
    async with await _get_browser_lock():
        try:
            page = await _ensure_page()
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
async def browser_takeover_snapshot(
    max_text_chars: int = 3000,
    max_elements: int = 100,
) -> str:
    """Read the current attached pre-opened browser page and number its elements.

    Returns URL, title, visible text, and elements such as:
      [1] button "Submit"
      [2] textbox "Search" value=""
    Use those indexes with browser_takeover_click, browser_takeover_fill and
    browser_takeover_select. Take a fresh snapshot after page changes.
    """
    max_text_chars = max(0, min(int(max_text_chars), 20_000))
    max_elements = max(1, min(int(max_elements), 300))
    async with await _get_browser_lock():
        try:
            page = await _ensure_page()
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
async def browser_takeover_click(index: int) -> str:
    """Click element [index] from the latest browser_takeover_snapshot."""
    async with await _get_browser_lock():
        try:
            page = await _ensure_page()
            locator = page.locator(f'[data-dsh-mcp-id="{int(index)}"]')
            if await locator.count() == 0:
                return (
                    f"Error: element [{index}] was not found on the current page. "
                    "Take a fresh browser_takeover_snapshot."
                )
            await locator.first.click(timeout=10_000)
            await asyncio.sleep(0.2)
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=3_000)
            except Exception:  # noqa: BLE001
                pass
            return (
                f"Clicked element [{index}]. "
                "Take a new browser_takeover_snapshot to see the result."
            )
        except Exception as exc:  # noqa: BLE001
            return f"Error clicking element [{index}]: {exc}"


@_tool
async def browser_takeover_fill(index: int, text: str) -> str:
    """Fill an input/textarea [index] with text, replacing its content."""
    async with await _get_browser_lock():
        try:
            page = await _ensure_page()
            locator = page.locator(f'[data-dsh-mcp-id="{int(index)}"]')
            if await locator.count() == 0:
                return (
                    f"Error: element [{index}] was not found on the current page. "
                    "Take a fresh browser_takeover_snapshot."
                )
            await locator.first.fill(text, timeout=10_000)
            return f"Filled element [{index}] with {len(text)} characters."
        except Exception as exc:  # noqa: BLE001
            return f"Error filling element [{index}]: {exc}"


@_tool
async def browser_takeover_select(index: int, option: str) -> str:
    """Choose an option in a <select> [index] by visible label or value."""
    async with await _get_browser_lock():
        try:
            page = await _ensure_page()
            locator = page.locator(f'[data-dsh-mcp-id="{int(index)}"]')
            if await locator.count() == 0:
                return (
                    f"Error: element [{index}] was not found on the current page. "
                    "Take a fresh browser_takeover_snapshot."
                )
            try:
                await locator.first.select_option(label=option, timeout=10_000)
            except Exception:  # noqa: BLE001
                await locator.first.select_option(value=option, timeout=10_000)
            return f"Selected option {option!r} in element [{index}]."
        except Exception as exc:  # noqa: BLE001
            return f"Error selecting option in element [{index}]: {exc}"


@_tool
async def browser_takeover_press(key: str) -> str:
    """Press a key or combination in the attached page (e.g. Enter, Control+L)."""
    async with await _get_browser_lock():
        try:
            page = await _ensure_page()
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
async def browser_takeover_back() -> str:
    """Go back one page in the attached browser's history."""
    async with await _get_browser_lock():
        try:
            page = await _ensure_page()
            await page.go_back(wait_until="domcontentloaded", timeout=15_000)
            return f"Went back. Current URL: {page.url}"
        except Exception as exc:  # noqa: BLE001
            return f"Error going back: {exc}"


@_tool
async def browser_takeover_screenshot(full_page: bool = False) -> list[Image | TextContent]:
    """Capture the attached pre-opened browser page as an image and return it."""
    async with await _get_browser_lock():
        try:
            page = await _ensure_page()
            SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
            path = SCREENSHOT_DIR / datetime.now().strftime("browser_takeover_%Y%m%d_%H%M%S_%f.png")
            await page.screenshot(path=str(path), full_page=bool(full_page))
            title = await page.title()
            text = (
                f"Browser takeover screenshot saved to: {path}\n"
                f"URL: {page.url}\nTitle: {title}"
            )
            return [TextContent(type="text", text=text), Image(path=str(path))]
        except Exception as exc:  # noqa: BLE001
            return [
                TextContent(
                    type="text",
                    text=f"Error taking browser takeover screenshot: {exc}",
                )
            ]


@_tool
async def browser_takeover_detach() -> str:
    """Disconnect from the attached browser without closing it or its tabs."""
    async with await _get_browser_lock():
        if _browser_name is None:
            return "No pre-opened browser is attached."
        browser_name = _browser_name
        await _detach_browser()
        return (
            f"Detached from {BROWSER_LABELS[browser_name]}. "
            "The browser and its tabs are still open."
        )


if __name__ == "__main__":
    mcp.run(transport="stdio")
