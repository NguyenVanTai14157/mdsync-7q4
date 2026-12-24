"""Convert Zendesk article HTML into clean Markdown."""

import re
from html import unescape
from urllib.parse import unquote

from bs4 import BeautifulSoup, NavigableString, Tag
from markdownify import markdownify

HEADINGS = ["h1", "h2", "h3", "h4", "h5", "h6"]
# markdownify drops images inside table cells and headings unless their direct
# parent tag is listed here.
IMAGE_PARENTS = [
    *["td", "th", "p", "div", "figure", "span", "a", "strong", "b", "em", "li"],
    *HEADINGS,
]
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
# Alt texts such as "mceclip12.png" are upload names, not descriptions.
FILENAME_ALT = re.compile(r"\S+\.(png|jpe?g|gif|webp)", re.IGNORECASE)
INVISIBLE_CHARS = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")

# Sign-off template repeated at the end of most articles.
CLOSING_HEADING = re.compile(
    r"That['’]s (all|it)[!.]?( Congratulations?!| It['’]s just that simple!)?"
)
CLOSING_PARAGRAPH = re.compile(
    r"(OptiSigns is (the|a) leader in digital signage software\. ?)?"
    r"If you have any additional questions[^.]*"
    r"reach out to our support team at ?support@optisigns\.com\.?"
    r"|If you have feedback on how to make the how-to guides better[^.]*"
    r"support@optisigns\.com\.?"
)


def article_to_markdown(title: str, url: str, html: str) -> str:
    """Return the article as Markdown, starting with its title and source URL."""
    title = " ".join(title.split())
    html = INVISIBLE_CHARS.sub("", html or "").replace("\xa0", " ")
    soup = BeautifulSoup(html, "html.parser")

    for tag in soup(["script", "style", "nav", "hr"]):
        tag.decompose()
    _remove_related_articles(soup)
    _remove_closing_template(soup)
    _flatten_code_blocks(soup)
    _merge_bold(soup)
    _link_embeds(soup)
    _clean_images(soup)
    _callout_tables_to_quotes(soup)
    _clean_headings(soup)
    _fix_links(soup, title)

    body = markdownify(
        str(soup),
        heading_style="ATX",
        bullets="-",
        escape_underscores=False,
        table_infer_header=True,
        keep_inline_images_in=IMAGE_PARENTS,
        code_language_callback=lambda pre: pre.get("data-language", ""),
    )
    return f"# {title}\n\nArticle URL: {url}\n\n{_tidy(body)}\n"


def _remove_related_articles(soup: BeautifulSoup) -> None:
    """Remove the generated "Related Articles" menu (its links carry ref=related)."""
    for heading in soup(HEADINGS):
        if heading.get_text(strip=True) != "Related Articles":
            continue
        menu = heading.find_next_sibling()
        links = menu("a", href=True) if menu and menu.name in ("ul", "ol") else []
        if links and all("ref=related" in link["href"] for link in links):
            menu.decompose()
            heading.decompose()


def _remove_closing_template(soup: BeautifulSoup) -> None:
    """Remove the promotional sign-off, keeping any real content around it."""
    for tag in soup([*HEADINGS, "p"]):
        pattern = CLOSING_PARAGRAPH if tag.name == "p" else CLOSING_HEADING
        if pattern.fullmatch(" ".join(tag.get_text().split())):
            tag.decompose()


def _merge_bold(soup: BeautifulSoup) -> None:
    """Join split bold runs, which would otherwise render as "**P****review**"."""
    for bold in soup(["strong", "b"]):
        if bold.find_parent(["strong", "b"]):
            bold.unwrap()
    for bold in soup(["strong", "b"]):
        previous = bold.previous_sibling
        if isinstance(previous, Tag) and previous.name in ("strong", "b"):
            for child in reversed(previous.contents[:]):
                bold.insert(0, child.extract())
            previous.decompose()


def _flatten_code_blocks(soup: BeautifulSoup) -> None:
    """Drop syntax-highlighting markup but keep line breaks and the language."""
    for pre in soup("pre"):
        classes = " ".join(c for t in [pre, *pre("code")] for c in t.get("class", []))
        language = re.search(r"language-(\w+)", classes)
        for br in pre("br"):
            br.replace_with("\n")
        code = pre.get_text().strip("\n")
        if not code.strip():
            pre.decompose()
            continue
        pre.clear()
        pre.append(NavigableString(code))
        if language and language.group(1) != "auto":
            pre["data-language"] = language.group(1)


def _link_embeds(soup: BeautifulSoup) -> None:
    """Replace embedded players, which Markdown cannot show, with a plain link."""
    for frame in soup(["iframe", "video"]):
        source = frame.find("source", src=True)
        src = frame.get("src") or (source["src"] if source else "")
        if not src:
            frame.decompose()
            continue
        link = soup.new_tag("a", href=f"https:{src}" if src.startswith("//") else src)
        link.string = frame.get("title") or "Embedded video"
        paragraph = soup.new_tag("p")
        paragraph.append(link)
        frame.replace_with(paragraph)


def _clean_images(soup: BeautifulSoup) -> None:
    for img in soup("img"):
        if not img.get("src") or img["src"].startswith("data:"):
            img.decompose()
        elif FILENAME_ALT.fullmatch(img.get("alt", "").strip()):
            img["alt"] = ""


def _callout_tables_to_quotes(soup: BeautifulSoup) -> None:
    """Turn single-column tables, used for NOTE/TIP boxes, into blockquotes."""
    for table in reversed(soup("table")):
        rows = [row.find_all(["td", "th"], recursive=False) for row in table("tr")]
        if any(len(cells) > 1 for cells in rows):
            continue
        quote = soup.new_tag("blockquote")
        for cells in rows:
            for cell in cells:
                cell.name = "div"
                cell.attrs = {}
                quote.append(cell.extract())
        table.replace_with(quote)


def _clean_headings(soup: BeautifulSoup) -> None:
    """Keep the title as the only H1 and remove empty or bold-wrapped headings."""
    for heading in soup(HEADINGS):
        if heading.name == "h1":
            heading.name = "h2"
        for bold in heading(["strong", "b"]):
            bold.unwrap()
        if not heading.get_text(strip=True):
            # Keep images and named anchors that were placed inside the heading.
            heading.name = "p"


def _fix_links(soup: BeautifulSoup, title: str) -> None:
    """Point in-page links at Markdown heading anchors and repair bare e-mails."""
    slugs = _heading_slugs(soup, title)
    for link in soup("a", href=True):
        href = link["href"].strip()
        if EMAIL.fullmatch(href):
            link["href"] = f"mailto:{href}"
        elif href.startswith("#"):
            heading = _find_target_heading(soup, href[1:])
            if heading is not None:
                link["href"] = f"#{slugs[id(heading)]}"


def _heading_slugs(soup: BeautifulSoup, title: str) -> dict[int, str]:
    """Map each heading to the anchor GitHub-style renderers generate for it."""
    used = {_slugify(title): 0}
    slugs = {}
    for heading in soup(HEADINGS):
        slug = _slugify(heading.get_text())
        if slug in used:
            used[slug] += 1
            slug = f"{slug}-{used[slug]}"
        used.setdefault(slug, 0)
        slugs[id(heading)] = slug
    return slugs


def _slugify(text: str) -> str:
    return re.sub(r"[^\w\- ]", "", " ".join(text.split()).lower()).replace(" ", "-")


def _find_target_heading(soup: BeautifulSoup, anchor: str) -> Tag | None:
    def normalize(value: str | None) -> str:
        return unescape(unquote(value or ""))

    if not anchor:
        return None
    anchor = normalize(anchor)
    target = soup.find(
        lambda tag: anchor in (normalize(tag.get("name")), normalize(tag.get("id")))
    )
    if target is None:
        return None
    if target.name in HEADINGS:
        return target
    return target.find_parent(HEADINGS) or target.find_next(HEADINGS)


def _tidy(markdown: str) -> str:
    """Strip trailing spaces and extra blank lines, leaving code blocks intact."""
    parts = re.split(r"(^```.*?^```$)", markdown, flags=re.MULTILINE | re.DOTALL)
    for i in range(0, len(parts), 2):
        text = re.sub(r"[ \t]+$", "", parts[i], flags=re.MULTILINE)
        text = re.sub(r"^(?:>\n)+(?=>|\n)", ">\n", text, flags=re.MULTILINE)
        parts[i] = re.sub(r"\n{3,}", "\n\n", text)
    return "".join(parts).strip()
