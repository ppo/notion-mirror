"""Uploaded icons of callouts.

In the Markdown of a page, Notion gives no usable link to them. The blocks of the page have one
(see `notion.md` – Common Facts).
"""

import html
import logging
import re

from notion_mirror.notion.client import NotionClient
from notion_mirror.notion.fetch import map_text
from notion_mirror.notion.ids import notion_url
from notion_mirror.repo.files import file_identity

_ICON = re.compile(r'(?<!\\)(?P<start><callout\b[^>]*?\sicon=")(?P<value>[^"]*)')
# The first one is for recent files, the second one for old files. A usable link has a signature.
_WITHOUT_LINK = re.compile(r"attachment:|https://[^/?]+/secure\.notion-static\.com/[^?]*$")
# These blocks are other items, with their own content.
_CHILD_ITEMS = ("child_page", "child_database")

log = logging.getLogger(__name__)


def add_icon_links(client: NotionClient, page_id: str, markdown: str) -> str:
    """Return the Markdown of a page with usable links to the uploaded icons of its callouts."""
    missing: set[str] = set()

    def collect(text: str) -> str:
        """Add the icons without link found in a text. The text doesn't change."""
        for match in _ICON.finditer(text):
            value = html.unescape(match["value"])
            if _WITHOUT_LINK.match(value):
                missing.add(file_identity(value))
        return text

    def replace(match: re.Match) -> str:
        """Return the start of a callout, with the link to its icon if there's one."""
        link = links.get(file_identity(html.unescape(match["value"])))
        return match["start"] + html.escape(link) if link else match[0]

    map_text(markdown, collect)
    if not missing:
        return markdown
    links = _find_links(client, page_id, missing)
    if lost := len(missing - links.keys()):
        log.warning("%s: %d icons of callouts not found", notion_url(page_id), lost)
    return map_text(markdown, lambda text: _ICON.sub(replace, text))


def _find_links(client: NotionClient, page_id: str, identities: set[str]) -> dict[str, str]:
    """Return the links to the icons with these identities. Stop when all of them are found."""
    links: dict[str, str] = {}
    parents = [page_id]
    for parent in parents:  # The list grows during the loop.
        for block in client.get_all(f"/blocks/{parent}/children"):
            kind = block["type"]
            icon = block[kind].get("icon") if kind == "callout" else None
            if icon and icon["type"] == "file":
                url = icon["file"]["url"]
                if file_identity(url) in identities:
                    links[file_identity(url)] = url
            if block.get("has_children") and kind not in _CHILD_ITEMS:
                parents.append(block["id"])
        if links.keys() == identities:
            break
    return links
