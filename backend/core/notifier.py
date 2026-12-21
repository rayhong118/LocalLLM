import html
import re
import logging
from typing import Optional, List, Tuple
import httpx
from backend import config

logger = logging.getLogger(__name__)

MAX_TELEGRAM_LEN = 4096

STATUS_EMOJIS = {
    "SUCCESS": "✅",
    "COMPLETED": "✅",
    "PARTIAL_SUCCESS": "🟡",
    "NO_RESULT": "⚪",
    "FAILED": "❌",
    "CANCELLED": "⏹️",
}


def markdown_to_telegram_html(text: str) -> str:
    """Safely converts basic markdown (**bold**, `code`, [link](url)) to Telegram HTML format."""
    escaped = html.escape(text)
    escaped = re.sub(r'\[([^\]]+)\]\((https?://[^\)]+)\)', r'<a href="\2">\1</a>', escaped)
    escaped = re.sub(r'\*\*([^*]+)\*\*', r'<b>\1</b>', escaped)
    escaped = re.sub(r'`([^`]+)`', r'<code>\1</code>', escaped)
    return escaped


def _strip_md_inline(text: str) -> str:
    """Strip inline markdown syntax for crisp plain-text/HTML-escaped summary lines."""
    s = re.sub(r'\[([^\]]+)\]\(https?://[^\)]+\)', r'\1', text)
    s = s.replace('**', '').replace('`', '')
    s = re.sub(r'\*(.+?)\*', r'\1', s)
    return re.sub(r'\s+', ' ', s).strip()


def _format_duration(duration_seconds: Optional[float]) -> str:
    if duration_seconds is None or duration_seconds < 0:
        return ""
    total = int(round(duration_seconds))
    if total < 60:
        return f"{total}s"
    mins, secs = divmod(total, 60)
    if mins < 60:
        return f"{mins}m {secs}s"
    hours, mins = divmod(mins, 60)
    return f"{hours}h {mins}m"


def _extract_compact_summary(clean_content: str, status: str) -> Tuple[List[str], bool]:
    """
    Extract high-signal summary lines from a task report (dropping tables & raw links).
    Returns (lines, has_warnings).
    """
    if not clean_content:
        return [], status == "FAILED"

    body_lines: List[str] = []
    has_warnings = False

    # 1. Extract **TL;DR:** line (used by upgraded afterMarket / premarket / briefing outputs)
    tldr_match = re.search(r'(?im)^\s*(?:>\s*)?\*\*TL;DR:\*\*\s*(.+)$', clean_content)
    if tldr_match:
        tldr = _strip_md_inline(tldr_match.group(1))
        if len(tldr) > 260:
            tldr = tldr[:257].rstrip() + "..."
        body_lines.append(tldr)

    # 2. Extract structured SUMMARY line (all site skills emit this)
    summary_match = re.search(r'(?im)^\s*(?:📊\s*)?\*\*SUMMARY:?\*\*:?\s*(.+)$', clean_content)
    if summary_match:
        summary_text = _strip_md_inline(summary_match.group(1))
        if len(summary_text) > 220:
            summary_text = summary_text[:217].rstrip() + "..."
        body_lines.append(summary_text)

    # 3. Extract up to 2 warning / failure bullets so silent degradations stand out immediately
    warn_bullets: List[str] = []
    in_warn_section = False
    for raw_line in clean_content.splitlines():
        line = raw_line.strip()
        if re.match(r'^#{2,4}\s+.*(?:⚠️|warning|failed\s+search|llm\s+error)', line, re.IGNORECASE):
            in_warn_section = True
            has_warnings = True
            continue
        if in_warn_section:
            if line.startswith('#') or line == '***' or line.startswith('📊'):
                in_warn_section = False
                continue
            if line.startswith(('-', '*')):
                bullet = _strip_md_inline(line.lstrip('-*').strip())
                if bullet and len(warn_bullets) < 2:
                    if len(bullet) > 140:
                        bullet = bullet[:137].rstrip() + "..."
                    warn_bullets.append(bullet)

    if warn_bullets:
        for b in warn_bullets:
            body_lines.append(f"⚠️ {b}")
    elif re.search(r'task status:\s*failed', clean_content, re.IGNORECASE):
        has_warnings = True
        body_lines.append("⚠️ Task reported internal errors.")

    # 4. Fallback for generic/error outputs with no TL;DR or SUMMARY line
    if not body_lines:
        for raw_line in clean_content.splitlines():
            line = raw_line.strip()
            if not line or line.startswith('#') or line.startswith('|') or line in ('***', '---'):
                continue
            snippet = _strip_md_inline(line)
            if snippet:
                if len(snippet) > 260:
                    snippet = snippet[:257].rstrip() + "..."
                body_lines.append(snippet)
                break

    return body_lines, has_warnings


def _build_inline_keyboard(task_id: int) -> Optional[dict]:
    dashboard_url = getattr(config, "TELEGRAM_DASHBOARD_URL", "").strip()
    if not dashboard_url or not dashboard_url.startswith(("http://", "https://")):
        return None
    return {
        "inline_keyboard": [
            [{"text": "Open Full Report", "url": dashboard_url}]
        ]
    }


def _build_summary_message(
    task_id: int,
    prompt: str,
    status: str,
    clean_content: str,
    duration_seconds: Optional[float] = None,
) -> Tuple[str, str, bool]:
    """Build compact HTML & plain-text triage messages. Returns (html_msg, plain_msg, has_warnings)."""
    status_emoji = STATUS_EMOJIS.get(status, "📋")
    display_prompt = (prompt[:117].rstrip() + "...") if prompt and len(prompt) > 120 else (prompt or "Task")
    dur = _format_duration(duration_seconds)
    dur_suffix = f" ({dur})" if dur else ""

    summary_lines, has_warnings = _extract_compact_summary(clean_content, status)

    header_html = f"{status_emoji} <b>{html.escape(display_prompt)}</b> · #{task_id}{html.escape(dur_suffix)}"
    header_plain = f"{status_emoji} {display_prompt} · #{task_id}{dur_suffix}"

    if summary_lines:
        body_html = "\n".join(html.escape(line) for line in summary_lines)
        body_plain = "\n".join(summary_lines)
        html_msg = f"{header_html}\n{body_html}"
        plain_msg = f"{header_plain}\n{body_plain}"
    else:
        html_msg = f"{header_html}\nStatus: {html.escape(status)}"
        plain_msg = f"{header_plain}\nStatus: {status}"

    return html_msg[:MAX_TELEGRAM_LEN], plain_msg[:MAX_TELEGRAM_LEN], has_warnings


def _build_full_message(task_id: int, prompt: str, status: str, clean_content: str) -> Tuple[str, str]:
    """Legacy full-output Telegram message formatter (when TELEGRAM_MODE=full)."""
    status_emoji = STATUS_EMOJIS.get(status, "📋")
    display_prompt = (prompt[:197].rstrip() + "...") if prompt and len(prompt) > 200 else (prompt or "")
    escaped_prompt = html.escape(display_prompt)

    header_html = (
        f"{status_emoji} <b>Task Completion Report</b>\n"
        f"<b>Task ID:</b> {task_id}\n"
        f"<b>Prompt:</b> {escaped_prompt}\n"
        f"<b>Status:</b> {status}\n\n"
        f"<b>Result:</b>\n"
    )
    trunc_suffix_html = "\n\n<i>(Result truncated for Telegram...)</i>"
    max_raw_len = min(3200, max(0, MAX_TELEGRAM_LEN - len(header_html) - len(trunc_suffix_html)))
    is_truncated = len(clean_content) > max_raw_len
    snippet = clean_content[:max_raw_len].rstrip() if is_truncated else clean_content
    formatted_result = markdown_to_telegram_html(snippet)

    while len(header_html) + len(formatted_result) + (len(trunc_suffix_html) if is_truncated else 0) > MAX_TELEGRAM_LEN and snippet:
        is_truncated = True
        overflow = (len(header_html) + len(formatted_result) + len(trunc_suffix_html)) - MAX_TELEGRAM_LEN
        step = max(overflow, 64)
        snippet = snippet[:-step].rstrip() if len(snippet) > step else ""
        formatted_result = markdown_to_telegram_html(snippet)

    if is_truncated:
        formatted_result += trunc_suffix_html

    fallback_header = (
        f"{status_emoji} Task Completion Report\n"
        f"Task ID: {task_id}\n"
        f"Prompt: {display_prompt}\n"
        f"Status: {status}\n\n"
        f"Result:\n"
    )
    fallback_trunc = "\n\n(Result truncated for Telegram...)"
    fallback_budget = max(0, MAX_TELEGRAM_LEN - len(fallback_header) - len(fallback_trunc))
    fallback_body = (
        clean_content[:fallback_budget].rstrip() + fallback_trunc
        if len(clean_content) > fallback_budget
        else clean_content
    )

    return (header_html + formatted_result)[:MAX_TELEGRAM_LEN], (fallback_header + fallback_body)[:MAX_TELEGRAM_LEN]


async def send_telegram_notification(
    task_id: int,
    prompt: str,
    status: str,
    result_content: str,
    duration_seconds: Optional[float] = None,
):
    """Sends a compact triage alert (default) or full report via the Telegram Bot API."""
    token = getattr(config, "TELEGRAM_BOT_TOKEN", None)
    chat_id = getattr(config, "TELEGRAM_CHAT_ID", None)

    if not token or not chat_id:
        logger.info("[Telegram] Notification skipped: Credentials not configured.")
        return

    # Strip raw data payload code blocks (e.g. wsdot-map-data)
    clean_content = re.sub(r'```(?:wsdot-map-data|[a-z0-9_-]+-data)[\s\S]*?```', '', result_content or '').strip()

    mode = getattr(config, "TELEGRAM_MODE", "summary").strip().lower()
    if mode == "full":
        message, fallback_text = _build_full_message(task_id, prompt, status, clean_content)
        disable_notification = False
    else:
        message, fallback_text, has_warnings = _build_summary_message(
            task_id, prompt, status, clean_content, duration_seconds=duration_seconds
        )
        # Keep routine empty runs silent; always buzz for hits, warnings, or failures
        disable_notification = (status == "NO_RESULT" and not has_warnings)

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    reply_markup = _build_inline_keyboard(task_id)

    payload = {
        "chat_id": chat_id,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
        "disable_notification": disable_notification,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup

    try:
        async with httpx.AsyncClient(trust_env=False) as client:
            resp = await client.post(url, json=payload, timeout=15)
            if resp.status_code == 200:
                logger.info(f"[Telegram] Notification sent for task {task_id} (mode={mode})")
            else:
                logger.warning(f"[Telegram] HTML parse failed ({resp.status_code}: {resp.text}); retrying with plain text fallback.")
                fallback_payload = {
                    "chat_id": chat_id,
                    "text": fallback_text,
                    "disable_web_page_preview": True,
                    "disable_notification": disable_notification,
                }
                if reply_markup:
                    fallback_payload["reply_markup"] = reply_markup
                fallback_resp = await client.post(url, json=fallback_payload, timeout=15)
                if fallback_resp.status_code == 200:
                    logger.info(f"[Telegram] Plain text fallback notification sent for task {task_id}")
                else:
                    logger.error(f"[Telegram] Plain text fallback also failed: {fallback_resp.text}")
    except Exception as e:
        logger.error(f"[Telegram] Connection failed: {type(e).__name__}: {e}")
