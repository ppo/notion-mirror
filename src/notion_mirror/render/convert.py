"""Turn Notion's Markdown into plain Markdown, wherever nothing gets lost.

Three steps, while placeholders replace the code:

1. Blocks: tags on their own lines, like toggles and colored list items.
2. Texts: formatting, mentions and links.
3. Blank lines.
"""

import html
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass

from notion_mirror.notion.fetch import CODE, parse_attributes
from notion_mirror.render.links import UNTITLED, Links, escape_text, is_notion_page, link
from notion_mirror.repo.files import URL, file_name, is_hosted_by_notion

# A placeholder is a number between two characters that no text contains.
_OPEN, _CLOSE = "\ue000", "\ue001"
_PLACEHOLDER = re.compile(rf"(?P<prefix>^[^\n{_OPEN}]*)?{_OPEN}(?P<number>\d+){_CLOSE}", re.M)

_TAG_LINE = re.compile(
    r"(?P<indent> *)<(?P<name>[a-z][a-z0-9-]*)(?P<attributes>(?: [^>]*?)?) ?(?P<empty>/?)>"
    r"(?P<rest>.*)"
)
_LIST_ITEM = re.compile(r" *(?:[-*+]|\d+\.) ")
_HEADING = re.compile(r" *#{1,4} ")

_MENTION = re.compile(r"(?<!\\)<mention\b([^>]*?)(?:/>|>(.*?)</mention>)")
_LINK_PREVIEW = re.compile(r"(?<!\\)<link-preview\b([^>]*?)/>")
_IMAGE = re.compile(r"(?<!\\)!\[(?P<caption>(?:[^\]\\]|\\.)*)(?P<middle>\]\(<?)(?P<url>[^\s<>()]+)")
_DESTINATION = re.compile(
    r"(?<!\\)\]\((?:<(?P<quoted>[^<>\n]*)>|(?P<plain>(?:[^\s()<\\]|\\.|\([^\s()]*\))+))\)"
)
_FORMATS = {"b": "**", "s": "~~", "i": "_"}


def convert(markdown: str, links: Links) -> str:
    """Return the content of a page as plain Markdown. The links start from its file."""
    text, codes = _hide_code(markdown)
    text = "\n".join(_Blocks(links).convert(text.split("\n")))
    text = _convert_links(text, links)
    text = _convert_formats(text)
    text = "\n".join(_space(text.split("\n")))
    return _show_code(text, codes)


# Code


def _hide_code(markdown: str) -> tuple[str, list[str]]:
    """Replace each piece of code by a placeholder. Return the text and the pieces."""
    codes: list[str] = []

    def hide(match: re.Match) -> str:
        """Keep a piece of code, and return its placeholder."""
        code, indent = match[0], ""
        if match["fence"]:
            indent = code[: len(code) - len(code.lstrip(" \t"))]
            code = "\n".join(line.removeprefix(indent) for line in code.split("\n"))
        elif not match["ticks"]:
            code = _inline_code(code)
        codes.append(code)
        return f"{indent}{_OPEN}{len(codes) - 1}{_CLOSE}"

    return CODE.sub(hide, markdown), codes


def _show_code(text: str, codes: list[str]) -> str:
    """Put the code back. All lines of a code block start like the first one."""

    def show(match: re.Match) -> str:
        """Return the code of a placeholder, with what comes before it on the line."""
        prefix = match["prefix"] or ""
        # Keep the `>` of a quote, but not the marker of a list item.
        start = re.sub(r"[^>\s]", " ", prefix)
        first, *others = codes[int(match["number"])].split("\n")
        others = [start + line if line else start.rstrip() for line in others]
        return "\n".join([prefix + first, *others])

    return _PLACEHOLDER.sub(show, text)


def _inline_code(tag: str) -> str:
    """Return a `<code>` tag with backticks: more of them if the code contains some."""
    code = tag.removeprefix("<code>").removesuffix("</code>")
    if not code.strip() or "\n" in code or "<br />" in code:
        return tag
    longest = max((len(ticks) for ticks in re.findall("`+", code)), default=0)
    ticks = "`" * (longest + 1)
    padding = " " if code.startswith("`") or code.endswith("`") else ""
    return f"{ticks}{padding}{code}{padding}{ticks}"


# Blocks


@dataclass(frozen=True)
class _Tag:
    """A tag, with the lines between its start and its end."""

    name: str
    attributes: dict[str, str]
    content: list[str]

    def split(self) -> tuple[str, list[str]]:
        """Return the text of the block, and the blocks nested in it."""
        if not self.content:
            return "", []
        return self.content[0], _strip(self.content[1:])

    def text(self) -> str:
        """Return the text of a block that can't contain others, e.g. a caption."""
        return " ".join(line for line in self.content if line)

    def colored(self, text: str) -> str:
        """Return a text with the color of the block, if it has one."""
        color = self.attributes.get("color")
        return f'<span color="{color}">{text}</span>' if color and text else text


class _Blocks:
    """Convert the tags that have their own lines, and what's in them."""

    def __init__(self, links: Links) -> None:
        """Choose the function that converts each tag."""
        self._links = links
        self._converters: dict[str, Callable[[_Tag], list[str] | None]] = {
            "toggle": self._toggle,
            "ul": self._list,
            "ol": self._list,
            "todo": self._todo,
            "p": self._paragraph,
            "quote": self._quote,
            "page": self._child,
            "database": self._child,
            "image": self._image,
            **dict.fromkeys(("h1", "h2", "h3", "h4"), self._heading),
            **dict.fromkeys(("bookmark", "pdf", "file", "audio", "video"), self._media),
        }

    def convert(self, lines: list[str]) -> list[str]:
        """Convert all blocks. The other tags stay, but not what they contain."""
        result: list[str] = []
        after_converted_item = False
        position = 0
        while position < len(lines):
            block, end = self._convert_block(lines, position)
            is_converted = block is not None
            block = block or lines[position:end]
            position = end
            if any(block):
                is_item = _LIST_ITEM.match(block[0] + " ") is not None
                # Notion writes blank lines around the tags, also between the items of a list.
                if is_item and (
                    after_converted_item or (is_converted and _follows_item(result, block[0]))
                ):
                    while result and not result[-1].strip():
                        result.pop()
                after_converted_item = is_item and is_converted
            result += block
        return result

    def _convert_block(self, lines: list[str], start: int) -> tuple[list[str] | None, int]:
        """Return the block at a line, or None if it doesn't change, and the next line."""
        match = _TAG_LINE.fullmatch(lines[start])
        if not match or match["name"] not in self._converters:
            return None, start + 1
        content, end = _content(lines, start, match)
        if content is None:
            return None, start + 1
        tag = _Tag(match["name"], parse_attributes(match["attributes"]), content)
        block = self._converters[tag.name](tag)
        if block is None:
            return None, start + 1
        return _indent(block, match["indent"]), end

    def _item(self, marker: str, tag: _Tag) -> list[str]:
        """Return a list item, with the nested blocks below its text."""
        text, children = tag.split()
        children = self.convert(children)
        if text and children and not _LIST_ITEM.match(children[0]):
            children = ["", *children]
        width = len(marker.partition(" ")[0]) + 1  # Without the box of a to-do.
        return [f"{marker} {tag.colored(text)}".rstrip(), *_indent(children, " " * width)]

    def _toggle(self, tag: _Tag) -> list[str]:
        """Return a toggle as a list item, or a toggle heading as a heading."""
        level = tag.attributes.get("heading", "").removeprefix("h")
        if not level:
            return self._item("-", tag)
        text, children = tag.split()
        heading = [f"{'#' * int(level)} {tag.colored(text)}".rstrip()]
        return [*heading, "", *self.convert(children)] if children else heading

    def _list(self, tag: _Tag) -> list[str] | None:
        """Return a list with colored items."""
        items: list[str] = []
        lines, position, number = tag.content, 0, 0
        while position < len(lines):
            if not lines[position]:
                position += 1
                continue
            match = _TAG_LINE.fullmatch(lines[position])
            content, end = _content(lines, position, match) if match else (None, position + 1)
            if content is None or match["name"] != "li":
                return None
            number += 1
            marker = "-" if tag.name == "ul" else f"{number}."
            items += self._item(marker, _Tag("li", parse_attributes(match["attributes"]), content))
            position = end
        return items

    def _todo(self, tag: _Tag) -> list[str]:
        """Return a colored to-do."""
        return self._item(f"- [{'x' if tag.attributes.get('checked') == 'true' else ' '}]", tag)

    def _paragraph(self, tag: _Tag) -> list[str] | None:
        """Return a paragraph. An empty one is only space, so it's left out."""
        text, children = tag.split()
        # Markdown has no nested paragraphs.
        return None if children else [tag.colored(text)]

    def _heading(self, tag: _Tag) -> list[str]:
        """Return a colored heading."""
        return [f"{'#' * int(tag.name[1])} {tag.colored(tag.text())}".rstrip()]

    def _quote(self, tag: _Tag) -> list[str]:
        """Return a quote that has a color or several blocks."""
        text, children = tag.split()
        lines = [tag.colored(text), *(["", *self.convert(children)] if children else [])]
        return [f"> {line}".rstrip() for line in lines]

    def _child(self, tag: _Tag) -> list[str]:
        """Return a link to a sub-page or a database, or to the original of a linked database."""
        url = tag.attributes.get("url", "")
        target = self._links.item(url) or self._links.item(
            tag.attributes.get("data-source-url", "")
        )
        return [tag.colored(target or link(tag.text() or UNTITLED, url))]

    def _image(self, tag: _Tag) -> list[str] | None:
        """Return an image. The color of its caption would be lost, so such an image stays."""
        if "color" in tag.attributes or "source" not in tag.attributes:
            return None
        return ["!" + link(tag.text(), tag.attributes["source"])]

    def _media(self, tag: _Tag) -> list[str] | None:
        """Return a link to a file or a website."""
        source = tag.attributes.get("source")
        if source is None:
            return None
        default = source if tag.name == "bookmark" else file_name(source) or source
        return [link(tag.text() or escape_text(default), source)]


def _content(lines: list[str], start: int, tag: re.Match) -> tuple[list[str] | None, int]:
    """Return the lines in a tag, or None if it doesn't end, and the line after it."""
    if tag["empty"]:
        return (None if tag["rest"] else []), start + 1
    any_tag = re.compile(rf"(?<!\\)<(/?){tag['name']}(?: [^>]*?)?(/?)>")
    depth = 1
    content = []
    for number in range(start, len(lines)):
        line = tag["rest"] if number == start else lines[number].removeprefix(tag["indent"])
        for other in any_tag.finditer(line):
            if other[1]:
                depth -= 1
            elif not other[2]:
                depth += 1
            if depth == 0:
                if line[other.end() :].strip():
                    return None, start + 1  # A text goes on after it.
                return _strip_end([*content, line[: other.start()]]), number + 1
        if number > start or line:
            content.append(line)
    return None, start + 1


def _strip_end(lines: list[str]) -> list[str]:
    """Return the lines without the blank ones at the end."""
    end = len(lines)
    while end and not lines[end - 1].strip():
        end -= 1
    return lines[:end]


def _strip(lines: list[str]) -> list[str]:
    """Return the lines without the blank ones at the start and at the end."""
    return _strip_end(_strip_end(lines)[::-1])[::-1]


def _indent(lines: list[str], indent: str) -> list[str]:
    """Return the lines with an indentation, except for the blank ones."""
    return [indent + line if line else line for line in lines]


def _width(line: str) -> int:
    """Return the number of spaces at the start of a line."""
    return len(line) - len(line.lstrip(" "))


def _follows_item(lines: list[str], line: str) -> bool:
    """Say if a line comes after an item of the same list, or after the text of its parent."""
    for previous in reversed(lines):
        if previous and _width(previous) <= _width(line):
            return _LIST_ITEM.match(previous + " ") is not None
    return False


# Texts


def _convert_links(text: str, links: Links) -> str:
    """Convert mentions, links and URLs of files."""

    def mention(match: re.Match) -> str:
        """Return a mention of a page or a database as a link. Others, e.g. of a user, stay."""
        url = parse_attributes(match[1]).get("url", "")
        if target := links.item(url):
            return target
        return link(match[2], url) if match[2] and is_notion_page(url) else match[0]

    def link_preview(match: re.Match) -> str:
        """Return a link preview as a link."""
        url = parse_attributes(match[1]).get("url", "")
        return link(escape_text(url), url)

    def image(match: re.Match) -> str:
        """Return the start of an image, or of a link if the image wasn't downloaded."""
        url = html.unescape(match["url"])
        if not links.is_missing(url):
            return match[0]
        caption = match["caption"] or escape_text(file_name(url))
        return f"[{caption}{match['middle']}{match['url']}"

    def destination(match: re.Match) -> str:
        """Return the end of a link, with a local destination if there's one."""
        url = html.unescape(match["quoted"] or match["plain"] or "")
        if target := links.destination(url):
            return f"](<{target}>)"
        if not is_hosted_by_notion(url):
            return match[0]
        size = links.missing_size(url)
        return (f" ({size})" if size else "") + f"](<{links.file(url)}>)"

    def other_url(match: re.Match) -> str:
        """Return the path of a file in the attribute of a tag."""
        url = html.unescape(match[0])
        return html.escape(links.file(url)) if is_hosted_by_notion(url) else match[0]

    text = _MENTION.sub(mention, text)
    text = _LINK_PREVIEW.sub(link_preview, text)
    text = _IMAGE.sub(image, text)
    text = _DESTINATION.sub(destination, text)
    return URL.sub(other_url, text)


def _convert_formats(text: str) -> str:
    """Convert bold, strikethrough and italic, but only where Markdown can express them."""
    for name, marker in _FORMATS.items():
        text = text.replace(f"</{name}><{name}>", "")
        text = re.sub(
            rf"(?<!\\)<{name}>(\s*)(.*?)(\s*)</{name}>",
            lambda match, marker=marker: _format(match, marker),
            text,
        )
    return text


def _format(match: re.Match, marker: str) -> str:
    """Return a formatted text, or its tag if the markers would have no effect there.

    Example: in `a**(b)**c`, the `**` stay visible, because of the characters around them.
    """
    space_before, content, space_after = match.groups()
    if not content:
        return space_before + space_after
    before = space_before or match.string[: match.start()][-1:]
    after = space_after or match.string[match.end() :][:1]
    is_word = marker == "_"  # `_` never works inside a word.
    starts = _is_edge(before) or not (is_word or _is_edge(content[0]))
    ends = _is_edge(after) or not (is_word or _is_edge(content[-1]))
    if starts and ends:
        return f"{space_before}{marker}{content}{marker}{space_after}"
    return match[0]


def _is_edge(char: str) -> bool:
    """Say if a character is a space or punctuation, or if there's none."""
    if not char or char[-1].isspace() or char in (_OPEN, _CLOSE):  # Code starts with a backtick.
        return True
    return unicodedata.category(char)[0] in "PS"


# Blank lines


def _space(lines: list[str]) -> list[str]:
    """Keep one blank line between blocks, and two before headings."""
    result: list[str] = []
    for line in _strip(lines):
        if not line.strip():
            if result[-1]:
                result.append("")
            continue
        if _HEADING.match(line) and _needs_space(result, line):
            result += ["", ""] if result[-1] else [""]
        result.append(line)
    return result


def _needs_space(lines: list[str], heading: str) -> bool:
    """Say if a heading starts a new part, rather than the page, a block or another heading."""
    if not lines:
        return False
    previous = lines[-1] or lines[-2]
    tag = _TAG_LINE.fullmatch(previous)
    return not (
        previous.strip() == "---"
        or _HEADING.match(previous)
        or _width(previous) < _width(heading)
        or (tag and not tag["empty"] and not tag["rest"])
    )
