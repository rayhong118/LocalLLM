import html
import re
import httpx
import logging
from backend import config

logger = logging.getLogger(__name__)

def markdown_to_telegram_html(text: str) -> str:
    """Safely converts basic markdown (**bold**, `code`, [link](url)) to Telegram HTML format."""
    # First escape raw HTML special characters
    escaped = html.escape(text)
    
    # [Text](Url) -> <a href="Url">Text</a>
    pattern_link = r'\[([^\]]+)\]\((https?://[^\)]+)\)'
    escaped = re.sub(pattern_link, r'<a href="\2">\1</a>', escaped)
    
    # **Bold** -> <b>Bold</b>
    escaped = re.sub(r'\*\*([^*]+)\*\*', r'<b>\1</b>', escaped)
    
    # `Code` -> <code>Code</code>
    escaped = re.sub(r'`([^`]+)`', r'<code>\1</code>', escaped)
    
    return escaped

async def send_telegram_notification(task_id: int, prompt: str, status: str, result_content: str):
    """Sends a completion/failure report via the Telegram Bot API."""
    token = getattr(config, "TELEGRAM_BOT_TOKEN", None)
    chat_id = getattr(config, "TELEGRAM_CHAT_ID", None)
    
    if not token or not chat_id:
        logger.info("[Telegram] Notification skipped: Credentials not configured.")
        return

    status_emojis = {
        "SUCCESS": "✅",
        "COMPLETED": "✅",
        "PARTIAL_SUCCESS": "🟡",
        "NO_RESULT": "⚪",
        "FAILED": "❌",
        "CANCELLED": "⏹️",
    }
    status_emoji = status_emojis.get(status, "📋")
    display_prompt = (prompt[:197].rstrip() + "...") if prompt and len(prompt) > 200 else (prompt or "")
    escaped_prompt = html.escape(display_prompt)

    # 1. Strip raw data payload code blocks (e.g. wsdot-map-data) before sending to Telegram
    clean_content = re.sub(r'```(?:wsdot-map-data|[a-z0-9_-]+-data)[\s\S]*?```', '', result_content or '').strip()

    header_html = (
        f"{status_emoji} <b>Task Completion Report</b>\n"
        f"<b>Task ID:</b> {task_id}\n"
        f"<b>Prompt:</b> {escaped_prompt}\n"
        f"<b>Status:</b> {status}\n\n"
        f"<b>Result:</b>\n"
    )
    trunc_suffix_html = "\n\n<i>(Result truncated for Telegram...)</i>"
    max_telegram_len = 4096

    # 2. Pre-truncate markdown before HTML formatting to prevent slicing tags in half
    #    and shrink further if HTML expansion pushes total length over 4096 chars.
    max_raw_len = min(3200, max(0, max_telegram_len - len(header_html) - len(trunc_suffix_html)))
    is_truncated = len(clean_content) > max_raw_len
    snippet = clean_content[:max_raw_len].rstrip() if is_truncated else clean_content
    formatted_result = markdown_to_telegram_html(snippet)

    while len(header_html) + len(formatted_result) + (len(trunc_suffix_html) if is_truncated else 0) > max_telegram_len and snippet:
        is_truncated = True
        overflow = (len(header_html) + len(formatted_result) + len(trunc_suffix_html)) - max_telegram_len
        step = max(overflow, 64)
        snippet = snippet[:-step].rstrip() if len(snippet) > step else ""
        formatted_result = markdown_to_telegram_html(snippet)

    if is_truncated:
        formatted_result += trunc_suffix_html

    message = (header_html + formatted_result)[:max_telegram_len]

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }

    try:
        async with httpx.AsyncClient(trust_env=False) as client:
            resp = await client.post(url, json=payload, timeout=15)
            if resp.status_code == 200:
                logger.info(f"[Telegram] Notification sent for task {task_id}")
            else:
                # Fallback: If Telegram fails with 400 (e.g. unclosed HTML tag), retry sending as plain text
                logger.warning(f"[Telegram] HTML parse failed ({resp.status_code}: {resp.text}); retrying with plain text fallback.")
                fallback_header = (
                    f"{status_emoji} Task Completion Report\n"
                    f"Task ID: {task_id}\n"
                    f"Prompt: {display_prompt}\n"
                    f"Status: {status}\n\n"
                    f"Result:\n"
                )
                fallback_trunc = "\n\n(Result truncated for Telegram...)"
                fallback_budget = max(0, max_telegram_len - len(fallback_header) - len(fallback_trunc))
                if len(clean_content) > fallback_budget:
                    fallback_body = clean_content[:fallback_budget].rstrip() + fallback_trunc
                else:
                    fallback_body = clean_content
                fallback_text = (fallback_header + fallback_body)[:max_telegram_len]
                fallback_payload = {
                    "chat_id": chat_id,
                    "text": fallback_text,
                    "disable_web_page_preview": True
                }
                fallback_resp = await client.post(url, json=fallback_payload, timeout=15)
                if fallback_resp.status_code == 200:
                    logger.info(f"[Telegram] Plain text fallback notification sent for task {task_id}")
                else:
                    logger.error(f"[Telegram] Plain text fallback also failed: {fallback_resp.text}")
    except Exception as e:
        logger.error(f"[Telegram] Connection failed: {e}")
