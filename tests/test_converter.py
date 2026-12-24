from converter import article_to_markdown

URL = "https://support.example.com/hc/en-us/articles/1-Demo"


def convert(html: str) -> str:
    """Return the converted body without the title and URL lines."""
    markdown = article_to_markdown("Demo", URL, html)
    header = f"# Demo\n\nArticle URL: {URL}\n\n"
    assert markdown.startswith(header)
    return markdown.removeprefix(header).rstrip("\n")


def test_keeps_headings_and_demotes_h1():
    assert convert("<h1>One</h1><h2><strong>Two</strong></h2>") == "## One\n\n## Two"


def test_keeps_code_block_without_highlighting_markup():
    html = (
        '<pre><code class="language-json">{<br>'
        '  <span class="token">"a_b"</span>: 1<br>}</code></pre>'
    )
    assert convert(html) == '```json\n{\n  "a_b": 1\n}\n```'


def test_keeps_relative_links():
    assert convert('<p><a href="/hc/en-us/x">X</a></p>') == "[X](/hc/en-us/x)"


def test_points_in_page_links_at_heading_anchor():
    html = (
        '<ul><li><a href="#WhatYoullNeed">Need</a></li></ul>'
        '<p><a name="WhatYoullNeed"></a></p><h2>What You\'ll Need</h2>'
    )
    assert convert(html) == "- [Need](#what-youll-need)\n\n## What You'll Need"


def test_turns_callout_table_into_quote():
    html = "<table><tr><td><b>NOTE</b></td></tr><tr><td>Be careful.</td></tr></table>"
    assert convert(html) == "> **NOTE**\n>\n> Be careful."


def test_keeps_data_table_with_images():
    html = (
        "<table><tr><td>Plan</td><td>Icon</td></tr>"
        '<tr><td>Pro</td><td><p><img src="https://x/i" alt="Star"></p></td></tr></table>'
    )
    assert convert(html) == (
        "| Plan | Icon |\n| --- | --- |\n| Pro | ![Star](https://x/i) |"
    )


def test_links_embedded_video():
    html = '<iframe src="//www.youtube.com/embed/1"></iframe>'
    assert convert(html) == "[Embedded video](https://www.youtube.com/embed/1)"


def test_merges_split_bold():
    assert convert("<p><b>P</b><b>review</b> it</p>") == "**Preview** it"


def test_removes_menu_and_sign_off_but_keeps_real_content():
    html = (
        "<h2>That's all!</h2><p>You can edit the wall later.</p>"
        "<p>OptiSigns is the leader in <a href='/'>digital signage software</a>. "
        "If you have any additional questions, feel free to reach out to our "
        "support team at support@optisigns.com.</p>"
        "<h2>Related Articles</h2><ul><li><a href='/a?ref=related'>A</a></li></ul>"
    )
    assert convert(html) == "You can edit the wall later."


def test_keeps_related_articles_written_by_the_author():
    html = "<h2>Related Articles</h2><ul><li><a href='/a'>A</a></li></ul>"
    assert convert(html) == "## Related Articles\n\n- [A](/a)"
