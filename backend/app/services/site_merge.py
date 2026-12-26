"""Block text merge for the site builder.

The browser text editor labels headings, paragraphs and quotes as
``tag-index`` (for example ``h1-0`` or ``p-2``). This module finds the same
blocks in the saved HTML and runs a small three-way merge:

* hand edit only -> keep the hand text
* generated change only -> apply the generated text
* both changed the same block to different text -> conflict; the hand text
  wins by default and both versions are returned to the owner
* lock expiry -> the pending hand edit is kept as the site version

Only text inside editable blocks changes. Scripts, styles, attributes and the
rest of the generated document stay as the model returned them.
"""

from __future__ import annotations

import html as html_lib
import re
from dataclasses import dataclass
from typing import Any

TEXT_TAGS = ("h1", "h2", "h3", "h4", "h5", "h6", "p", "blockquote")
SKIP_TAGS = {"script", "style", "noscript", "template"}
TAG_LABELS = {
    "h1": "Heading 1",
    "h2": "Heading 2",
    "h3": "Heading 3",
    "h4": "Heading 4",
    "h5": "Heading 5",
    "h6": "Heading 6",
    "p": "Paragraph",
    "blockquote": "Quote",
}

_TAG_RE = re.compile(
    r"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<![^>]*>|<\?.*?\?>|"
    r"</?([a-zA-Z][\w:-]*)((?:\"[^\"]*\"|'[^']*'|[^'\">])*)>",
    re.DOTALL,
)
_INNER_TAG_RE = re.compile(r"<[^>]*>", re.DOTALL)
_SPACE_RE = re.compile(r"\s+")


def clean_text(value: str | None) -> str:
    return _SPACE_RE.sub(" ", value or "").strip()


def inner_text(inner_html: str) -> str:
    without_comments = re.sub(r"<!--.*?-->", " ", inner_html, flags=re.DOTALL)
    stripped = _INNER_TAG_RE.sub(" ", without_comments)
    return clean_text(html_lib.unescape(stripped))


@dataclass
class Block:
    id: str
    tag: str
    start: int
    inner_start: int
    inner_end: int
    end: int
    outer: str
    text: str

    @property
    def label(self) -> str:
        number = self.id.rsplit("-", 1)[-1]
        try:
            position = int(number) + 1
        except ValueError:
            position = 1
        return f"{TAG_LABELS.get(self.tag, 'Text')} {position}"


def extract_blocks(html: str) -> list[Block]:
    """Find editable text blocks in document order with source offsets."""
    blocks: list[Block] = []
    open_by_tag: dict[str, list[Block]] = {}
    skip_depth = 0
    skip_stack: list[str] = []
    # The browser editor numbers every editable element across the document:
    # h1-0, p-1, h2-2, p-3. Use the same global index so IDs match.
    element_index = 0

    for match in _TAG_RE.finditer(html or ""):
        raw = match.group(0)
        tag = match.group(1)
        if tag is None:
            continue
        tag = tag.lower()
        attrs = match.group(2) or ""
        closing = raw.startswith("</")
        self_closing = attrs.rstrip().endswith("/")

        if tag in SKIP_TAGS and not self_closing:
            if not closing:
                skip_stack.append(tag)
                skip_depth += 1
            else:
                if tag in skip_stack:
                    # Close the nearest matching skip tag.
                    index = len(skip_stack) - 1 - skip_stack[::-1].index(tag)
                    del skip_stack[index:]
                    skip_depth = len(skip_stack)
            continue

        if tag not in TEXT_TAGS or skip_depth > 0:
            continue

        if not closing:
            if self_closing:
                continue
            index = element_index
            element_index += 1
            block = Block(
                id=f"{tag}-{index}",
                tag=tag,
                start=match.start(),
                inner_start=match.end(),
                inner_end=match.end(),
                end=match.end(),
                outer="",
                text="",
            )
            blocks.append(block)
            open_by_tag.setdefault(tag, []).append(block)
        else:
            stack = open_by_tag.get(tag)
            if not stack:
                continue
            block = stack.pop()
            block.inner_end = match.start()
            block.end = match.end()
            block.outer = html[block.start : block.end]
            block.text = inner_text(html[block.inner_start : block.inner_end])

    return blocks


def _block_map(blocks: list[Block]) -> dict[str, Block]:
    return {block.id: block for block in blocks}


def replace_block_text(html: str, block_id: str, text: str) -> str:
    """Set one editable block's text. Returns the HTML unchanged if missing."""
    block = _block_map(extract_blocks(html)).get(block_id)
    if block is None:
        return html
    safe = html_lib.escape(text, quote=False)
    return html[: block.inner_start] + safe + html[block.inner_end :]


def _apply_edits(html: str, edits: list[tuple[int, int, str]]) -> str:
    result = html
    for start, end, replacement in sorted(edits, key=lambda item: item[0], reverse=True):
        result = result[:start] + replacement + result[end:]
    return result


def _insert_before_body_end(html: str, elements: list[str]) -> str:
    if not elements:
        return html
    snippet = "\n" + "\n".join(elements) + "\n"
    marker = re.search(r"</body\s*>", html, flags=re.IGNORECASE)
    if marker is None:
        return html + snippet
    return html[: marker.start()] + snippet + html[marker.start() :]


def merge_site_html(base_html: str, hand_html: str, generated_html: str) -> dict[str, Any]:
    """Three-way merge that keeps every hand edit and lists conflicts."""
    base_blocks = _block_map(extract_blocks(base_html))
    hand_blocks = _block_map(extract_blocks(hand_html))
    gen_blocks = extract_blocks(generated_html)

    edits: list[tuple[int, int, str]] = []
    merged: list[dict[str, str]] = []
    conflicts: list[dict[str, str]] = []
    moved_ids: set[str] = set()

    for gen in gen_blocks:
        base = base_blocks.get(gen.id)
        hand = hand_blocks.get(gen.id)
        base_text = base.text if base is not None else None
        hand_text = hand.text if hand is not None else (base_text or "")
        generated_text = gen.text
        hand_changed = hand is not None and base is not None and hand_text != base_text
        gen_changed = base is None or generated_text != base_text

        if hand_changed and gen_changed and clean_text(hand_text) != clean_text(generated_text):
            final = hand_text
            conflicts.append(
                {
                    "block_id": gen.id,
                    "label": gen.label,
                    "hand": hand_text,
                    "generated": generated_text,
                    "chosen": "hand",
                }
            )
            merged.append(
                {
                    "block_id": gen.id,
                    "label": gen.label,
                    "reason": "conflict; hand edit kept by default",
                    "text": final,
                }
            )
        elif hand_changed and gen_changed:
            final = hand_text
            merged.append(
                {
                    "block_id": gen.id,
                    "label": gen.label,
                    "reason": "both sides made the same change",
                    "text": final,
                }
            )
        elif hand_changed:
            final = hand_text
            merged.append(
                {
                    "block_id": gen.id,
                    "label": gen.label,
                    "reason": "hand edit kept",
                    "text": final,
                }
            )
        elif gen_changed:
            final = generated_text
            merged.append(
                {
                    "block_id": gen.id,
                    "label": gen.label,
                    "reason": "generated change applied",
                    "text": final,
                }
            )
        else:
            final = generated_text

        if final != gen.text:
            edits.append((gen.inner_start, gen.inner_end, html_lib.escape(final, quote=False)))

    # Hand edits to blocks the generated version removed, or hand-added blocks.
    appended: list[str] = []
    for block_id, hand in hand_blocks.items():
        if block_id in moved_ids or hand.id in {gen.id for gen in gen_blocks}:
            continue
        base = base_blocks.get(block_id)
        if base is None:
            if not hand.text:
                continue
            appended.append(hand.outer)
            moved_ids.add(block_id)
            merged.append(
                {
                    "block_id": hand.id,
                    "label": hand.label,
                    "reason": "hand block kept",
                    "text": hand.text,
                }
            )
        elif hand.text != base.text and hand.text and hand.outer:
            appended.append(hand.outer)
            moved_ids.add(block_id)
            merged.append(
                {
                    "block_id": hand.id,
                    "label": hand.label,
                    "reason": "hand edit kept after generated version removed the block",
                    "text": hand.text,
                }
            )

    result = _apply_edits(generated_html, edits)
    result = _insert_before_body_end(result, appended)
    return {"html": result, "merged": merged, "conflicts": conflicts}
