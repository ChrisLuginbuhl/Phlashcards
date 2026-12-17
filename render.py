"""Turning stored card text into safe HTML, and reading the Claude-written `questions` field."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import nh3
from markupsafe import Markup, escape

ALLOWED_TAGS = {
    "p", "br", "em", "i", "strong", "b", "u", "s", "a", "ul", "ol", "li", "blockquote",
    "code", "pre", "h2", "h3", "h4", "span", "sub", "sup",
}
ALLOWED_ATTRIBUTES = {"a": {"href", "title"}}
_HTML_HINT = re.compile(r"<\s*(p|br|div|ul|ol|li|em|strong|b|i|h\d|blockquote|pre|span)\b", re.I)
_BLANK = re.compile(r"\[\[(.+?)\]\]", re.S)


def is_html(text: str) -> bool:
    return bool(_HTML_HINT.search(text or ""))


def clean_html(html: str) -> str:
    return nh3.clean(html or "", tags=ALLOWED_TAGS, attributes=ALLOWED_ATTRIBUTES, link_rel="noopener noreferrer")


def plain_to_html(text: str) -> str:
    """Plain text (e.g. from the Notes Shortcut): blank lines start paragraphs, single newlines become <br>."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", (text or "").replace("\r\n", "\n")) if p.strip()]
    return "".join(f"<p>{escape(p)}</p>".replace("\n", "<br>") for p in paras)


def body_html(body: str) -> Markup:
    """Any stored body (old CKEditor HTML, Quill HTML or plain text) as safe HTML."""
    if not body or not body.strip():
        return Markup("")
    html = clean_html(body) if is_html(body) else plain_to_html(body)
    return Markup(html)


def html_to_text(html: str) -> str:
    """Rough plain text from HTML, for matching blanks against old HTML cards."""
    text = re.sub(r"<br\s*/?>", "\n", html or "", flags=re.I)
    text = re.sub(r"</(p|div|li|h\d|blockquote)>", "\n\n", text, flags=re.I)
    text = nh3.clean(text, tags=set())
    return (text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<")
            .replace("&gt;", ">").replace("&quot;", '"').replace("&#39;", "'"))


@dataclass
class Recall:
    kind: str = "none"                       # "blanks", "questions" or "none"
    blanks_html: Markup = Markup("")
    blank_count: int = 0
    items: list[str] = field(default_factory=list)


def parse_recall(raw: str) -> Recall:
    """
    The `questions` field holds either JSON written by Claude:
        {"type": "blanks", "text": "Card text with [[hidden phrase]] markers"}
        {"type": "questions", "items": ["Question one?", "Question two?"]}
    or, if you type it by hand in Airtable, one question per line. Anything else is ignored.
    """
    raw = (raw or "").strip()
    if not raw:
        return Recall()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        lines = [ln.strip(" -•\t") for ln in raw.splitlines() if ln.strip(" -•\t")]
        return Recall(kind="questions", items=lines) if lines else Recall()

    if isinstance(data, dict) and data.get("type") == "blanks" and isinstance(data.get("text"), str):
        html, n = blanks_to_html(data["text"])
        return Recall(kind="blanks", blanks_html=html, blank_count=n) if n else Recall()
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        items = [str(q).strip() for q in data["items"] if str(q).strip()]
        return Recall(kind="questions", items=items) if items else Recall()
    if isinstance(data, list):
        items = [str(q).strip() for q in data if str(q).strip()]
        return Recall(kind="questions", items=items) if items else Recall()
    return Recall()


def blanks_to_html(text: str) -> tuple[Markup, int]:
    """Plain text with [[answer]] markers -> paragraphs where each answer is a tap-to-reveal button."""
    count = 0

    def para(p: str) -> str:
        nonlocal count
        out, pos = [], 0
        for m in _BLANK.finditer(p):
            out.append(str(escape(p[pos:m.start()])))
            count += 1
            answer = escape(m.group(1).strip())
            out.append(
                f'<button type="button" class="blank" aria-label="Hidden: tap to reveal">'
                f'<span class="answer">{answer}</span></button>'
            )
            pos = m.end()
        out.append(str(escape(p[pos:])))
        return "<p>" + "".join(out).replace("\n", "<br>") + "</p>"

    paras = [p.strip() for p in re.split(r"\n\s*\n", (text or "").replace("\r\n", "\n")) if p.strip()]
    return Markup("".join(para(p) for p in paras)), count


def image_urls(images: list[dict]) -> list[dict]:
    """Airtable attachments -> [{'src', 'full', 'name'}] for image files only."""
    out = []
    for a in images or []:
        if not str(a.get("type", "image/")).startswith("image/"):
            continue
        large = (a.get("thumbnails") or {}).get("large", {}).get("url")
        out.append({"src": large or a.get("url"), "full": a.get("url"), "name": a.get("filename", "image")})
    return out
