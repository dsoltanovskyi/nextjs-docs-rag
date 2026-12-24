from app.chunking import anchor_of, load_chunks, pack, slug_of
from pathlib import Path


def words(text: str) -> int:
    return len(text.split())


def write(root: Path, name: str, text: str) -> None:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text)


def test_slug_and_anchor():
    assert slug_of(Path("01-app/02-guides/index.mdx")) == "app/guides"
    assert anchor_of("Using `next/font` with [CSS](/x)?") == "using-nextfont-with-css"


def test_headings_fences_and_router_stubs(tmp_path):
    write(tmp_path, "01-app/01-fonts.mdx", """---
title: Fonts
---
Intro.

## Local fonts

```sh
# not a heading
```

<AppOnly>app only text</AppOnly>

<PagesOnly>pages only text</PagesOnly>

## Local fonts

Again.
""")
    write(tmp_path, "02-pages/01-fonts.mdx", "---\ntitle: Fonts\nsource: app/fonts\n---\n")
    chunks = load_chunks(tmp_path, 450, words)
    app = [c for c in chunks if c.path.startswith("01-app")]
    pages = [c for c in chunks if c.path.startswith("02-pages")]

    assert [c.heading for c in app] == [
        "App Router > Fonts", "App Router > Fonts > Local fonts", "App Router > Fonts > Local fonts"]
    assert app[1].url == "https://nextjs.org/docs/app/fonts#local-fonts"
    assert app[2].anchors == ["local-fonts-1"]
    assert "# not a heading" in app[1].content
    assert "app only" in app[1].content and "pages only" not in app[1].content
    assert "pages only" in pages[1].content and "app only" not in pages[1].content


def test_pack_respects_limit_even_for_one_long_line():
    pieces = pack(["a b c", " ".join("x" * 25)], 10, words, "\n\n")
    assert all(words(p) <= 10 for p in pieces)
    assert sum(words(p) for p in pieces) == 28
