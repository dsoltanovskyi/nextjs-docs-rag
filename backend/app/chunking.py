"""Markdown docs -> chunks, split by headings. Pure functions, no database."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

SITE = "https://nextjs.org/docs"
ROUTERS = {"app": "App Router", "pages": "Pages Router"}
FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
HEADING = re.compile(r"^(#{1,4})\s+(.+?)\s*$")


@dataclass
class Chunk:
    path: str
    chunk_index: int
    url: str
    heading: str
    anchors: list[str]
    content: str

    @property
    def text(self) -> str:
        """What gets embedded and reranked: the heading gives the chunk its context."""
        return f"{self.heading}\n\n{self.content}"


def slug_of(relative: Path) -> str:
    """01-app/02-guides/index.mdx -> app/guides"""
    parts = [re.sub(r"^\d+-", "", p) for p in relative.with_suffix("").parts]
    if parts and parts[-1] == "index":
        parts.pop()
    return "/".join(parts)


def anchor_of(title: str) -> str:
    """Same rule as GitHub / nextjs.org heading ids."""
    title = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", title).replace("`", "")
    return re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")


def parse_file(text: str) -> tuple[dict[str, str], str]:
    """Split the `---` frontmatter from the body."""
    meta: dict[str, str] = {}
    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not match:
        return meta, text
    for line in match[1].splitlines():
        field = re.match(r"^(title|source):\s*(.+)$", line)
        if field:
            meta[field[1]] = field[2].strip().strip("'\"")
    return meta, text[match.end():]


def clean(body: str, router: str) -> str:
    """Drop editor comments and the content meant for the other router."""
    body = re.sub(r"^\{/\*.*?\*/\}\s*$", "", body, flags=re.M | re.S)
    other = {"app": "PagesOnly", "pages": "AppOnly"}.get(router)
    if other:
        body = re.sub(rf"<{other}>.*?</{other}>", "", body, flags=re.S)
    return re.sub(r"</?(AppOnly|PagesOnly)>", "", body)


def blocks(body: str) -> list[str]:
    """Paragraphs and whole code fences. A `#` inside a fence is never a heading."""
    result: list[str] = []
    current: list[str] = []
    fence = ""

    def flush() -> None:
        if current:
            result.append("\n".join(current))
            current.clear()

    for line in body.splitlines():
        marker = FENCE.match(line)
        if fence:
            current.append(line)
            # A closing fence: same character, at least as long, nothing after it.
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
                flush()
        elif marker:
            flush()
            fence = marker[1]
            current.append(line)
        elif HEADING.match(line):
            flush()
            result.append(line)
        elif not line.strip():
            flush()
        else:
            current.append(line)
    flush()
    return result


def sections(body: str) -> list[tuple[list[tuple[str, str]], list[str]]]:
    """[(heading stack as (title, anchor), blocks)], one per heading."""
    stack: list[tuple[int, str, str]] = []
    seen: dict[str, int] = {}
    result: list[tuple[list[tuple[str, str]], list[str]]] = [([], [])]
    for block in blocks(body):
        match = HEADING.match(block) if "\n" not in block else None
        if not match:
            result[-1][1].append(block)
            continue
        level, title = len(match[1]), match[2]
        anchor = anchor_of(title)
        count = seen.get(anchor, 0)
        seen[anchor] = count + 1
        if count:
            anchor = f"{anchor}-{count}"
        stack = [h for h in stack if h[0] < level] + [(level, title.replace("`", ""), anchor)]
        result.append(([(t, a) for _, t, a in stack], []))
    return result


def pack(parts: list[str], limit: int, count: Callable[[str], int], sep: str) -> list[str]:
    """Greedily join parts into pieces of at most `limit` tokens."""
    pieces: list[str] = []
    current: list[str] = []
    size = 0
    for part in parts:
        n = count(part)
        inner = "\n" if "\n" in part else " "
        if n > limit and inner in part:  # too big by itself: split by lines, then words
            if current:
                pieces.append(sep.join(current))
                current, size = [], 0
            pieces += pack(part.split(inner), limit, count, inner)
            continue
        if current and size + n > limit:
            pieces.append(sep.join(current))
            current, size = [], 0
        current.append(part)
        size += n
    if current:
        pieces.append(sep.join(current))
    return pieces


def load_chunks(docs_dir: Path, max_tokens: int, count: Callable[[str], int]) -> list[Chunk]:
    files = sorted(p for p in docs_dir.rglob("*") if p.suffix in (".md", ".mdx"))
    pages = {slug_of(p.relative_to(docs_dir)): parse_file(p.read_text()) for p in files}
    chunks: list[Chunk] = []

    for file in files:
        relative = file.relative_to(docs_dir)
        slug = slug_of(relative)
        meta, body = pages[slug]
        router = slug.split("/")[0]
        # Many Pages Router files only point to an App Router page via `source:`.
        if "source" in meta:
            body = pages[meta["source"]][1] + "\n\n" + body
        page_title = meta.get("title", slug or "Next.js Docs")
        root = ([ROUTERS[router]] if router in ROUTERS else []) + [page_title]
        url = f"{SITE}/{slug}" if slug else SITE

        index = 0
        for stack, parts in sections(clean(body, router)):
            if not parts:
                continue
            heading = " > ".join(root + [title for title, _ in stack])
            limit = max(max_tokens - count(heading), 50)
            for content in pack(parts, limit, count, "\n\n"):
                chunks.append(Chunk(
                    path=relative.as_posix(),
                    chunk_index=index,
                    url=f"{url}#{stack[-1][1]}" if stack else url,
                    heading=heading,
                    anchors=[anchor for _, anchor in stack],
                    content=content,
                ))
                index += 1
    return chunks
