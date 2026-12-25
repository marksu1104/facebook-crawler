"""Build bounded post digests that lead with the matched words and the post itself."""
import re
from datetime import datetime, timezone
from html import escape
from zoneinfo import ZoneInfo

from .telegram import _post_link


def normalize_published_at(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return ""
    try:
        if isinstance(value, (int, float)) or re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
            seconds = float(value)
            if seconds >= 1_000_000_000_000:
                seconds /= 1000
            result = datetime.fromtimestamp(seconds, timezone.utc)
        else:
            result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if result.tzinfo is None or not 2004 <= result.year <= 2100:
            return ""
        return result.astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError, OSError):
        return ""


def format_time(value, timezone_name, *, with_offset=True):
    normalized = normalize_published_at(value)
    if not normalized:
        return "未提供"
    local = datetime.fromisoformat(normalized).astimezone(ZoneInfo(timezone_name))
    return local.strftime("%Y-%m-%d %H:%M:%S %z" if with_offset else "%Y-%m-%d %H:%M:%S")


def short_time(value, timezone_name, now):
    """Leave out the date for today and the year for this year."""
    normalized = normalize_published_at(value)
    if not normalized:
        return "未提供"
    zone = ZoneInfo(timezone_name)
    local, today = datetime.fromisoformat(normalized).astimezone(zone), datetime.fromisoformat(now).astimezone(zone)
    if local.date() == today.date():
        return local.strftime("%H:%M")
    return local.strftime("%m/%d %H:%M" if local.year == today.year else "%Y/%m/%d %H:%M")


def preview(value, limit, *, preserve_lines=False):
    text = str(value or "")
    if preserve_lines:
        lines = [re.sub(r"[^\S\n]+", " ", line).strip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    else:
        text = re.sub(r"\s+", " ", text).strip()
    encoded = text.encode("utf-16-le", errors="replace")
    if len(encoded) <= limit * 2:
        return text
    return encoded[:(limit - 1) * 2].decode("utf-16-le", errors="ignore") + "…"


def post_title(post):
    words = preview("、".join(post.get("hits") or []), 40) or "新貼文"
    return escape(f"{words} · {preview(post.get('author') or '未提供發文者', 60)}")


def post_body(post, timezone_name, sent_at):
    published = short_time(post.get("published_at", ""), timezone_name, sent_at)
    if published == "未提供":
        page_time = preview(post.get("posted_at"), 80)
        published = "精確時間未取得" + (f"（頁面顯示 {page_time}）" if page_time else "")
    detected = short_time(post.get("first_seen", ""), timezone_name, sent_at)
    # The phone shows its own local time, so name the zone when it is not the default one.
    zone = "" if timezone_name == "Asia/Taipei" else f"（{timezone_name}）"
    content = escape(preview(post.get("content"), 240, preserve_lines=True))
    return f"<blockquote>{content}</blockquote>\n<i>{escape(f'發文 {published} · 偵測 {detected}{zone}')}</i>"


def build_digests(posts, timezone_name, sent_at, explicit_test=False):
    """Return (posts, text) per message. A single post leaves its link to the button below it."""
    icon = "🧪 測試 · " if explicit_test else "🔔 "
    links = [escape(_post_link(post["url"]), quote=True) for post in posts]
    if len(posts) == 1:
        return [(posts, f"<b>{icon}{post_title(posts[0])}</b>\n{post_body(posts[0], timezone_name, sent_at)}")]
    words = preview("、".join(dict.fromkeys(word for post in posts for word in post.get("hits") or [])), 60)
    heading = f"<b>{icon}{len(posts)} 篇新貼文{escape(' · ' + words if words else '')}</b>"
    messages = []
    current_posts = []
    text = heading
    for index, (post, link) in enumerate(zip(posts, links), 1):
        entry = (f"<b>{index} · {post_title(post)}</b>\n{post_body(post, timezone_name, sent_at)}\n"
                 f'<a href="{link}">開啟原文 ↗</a>')
        separator = "\n\n────────────\n\n" if current_posts else "\n\n"
        if len((text + separator + entry).encode("utf-16-le")) > 3900 * 2:
            if not current_posts:
                raise ValueError("單篇通知過長，無法保留完整原文連結。")
            messages.append((current_posts, text))
            current_posts, text = [], heading
            separator = "\n\n"
        if len((text + separator + entry).encode("utf-16-le")) > 3900 * 2:
            raise ValueError("單篇通知過長，無法保留完整原文連結。")
        current_posts.append(post)
        text += separator + entry
    if current_posts:
        messages.append((current_posts, text))
    if len(messages) > 1:
        messages = [(batch, text.replace("</b>", f" · 第 {index}/{len(messages)} 則</b>", 1))
                    for index, (batch, text) in enumerate(messages, 1)]
    return messages
