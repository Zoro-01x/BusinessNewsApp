"""Server-rendered story pages (Phase 4) — Python mirror of
functions/_lib/story-ssr.js. Canonical /story/{id} URLs carry story-specific
meta tags and the headline + summary in the initial HTML; the SPA shell
hydrates over it. Keep behaviour in step with the JS implementation.
"""
import html as _html
import re

from text_cleaning import strip_publisher_navigation

CANONICAL_ORIGIN = "https://wordds.pages.dev"

_STORY_PATH_RE = re.compile(r"^/story/(\d+)(?:-[^/]*)?/?$")


def escape_html(value):
    return _html.escape(str(value or ""), quote=True)


def story_path(story_id):
    try:
        return f"/story/{int(story_id)}"
    except (TypeError, ValueError):
        return "/app"


def parse_story_path(pathname):
    """Return the numeric story id for /story/{id}(-slug)? paths, else None."""
    match = _STORY_PATH_RE.match(str(pathname or ""))
    return match.group(1) if match else None


def upgrade_image_https(url):
    value = str(url or "").strip()
    if value.lower().startswith("http://"):
        return "https://" + value[7:]
    return value if value.lower().startswith("https://") else ""


def _clean_summary(text):
    return re.sub(r"\s+", " ", strip_publisher_navigation(text or "")).strip()


def _truncate_description(text, limit=200):
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(value) <= limit:
        return value
    cut = value[:limit]
    last_space = cut.rfind(" ")
    return (cut[:last_space] if last_space > limit * 0.6 else cut).strip()


def story_meta(story, origin=CANONICAL_ORIGIN):
    headline = str(story.get("headline") or "").strip() or "wordds."
    summary = _clean_summary(story.get("summary_60") or "")
    description = _truncate_description(summary) or f"{headline} — business news in 60 wordds."
    published = str(story.get("published_at") or story.get("created_at") or "").strip()
    return {
        "title": f"{headline} — wordds.",
        "headline": headline,
        "description": description,
        "summary": summary,
        "image": upgrade_image_https(story.get("image_url")),
        "url": f"{origin}{story_path(story.get('id'))}",
        "published": published or None,
    }


def _date_label(story):
    raw = str(story.get("published_at") or story.get("created_at") or "").strip()
    match = re.match(r"^(\d{4}-\d{2}-\d{2})", raw)
    return match.group(1) if match else ""


def prerender_main(story):
    if not story:
        return (
            '<article class="ssr-story"><h1>Story not found</h1>'
            "<p>This story is unavailable.</p></article>"
        )
    meta = story_meta(story)
    byline = " · ".join(part for part in [story.get("source_name"), _date_label(story)] if part)
    summary_text = meta["summary"] or meta["description"]
    html = (
        f'<article class="ssr-story"><h1>{escape_html(meta["headline"])}</h1>'
        f"<p>{escape_html(summary_text)}</p>"
    )
    if byline:
        html += f'<p class="ssr-story-meta">{escape_html(byline)}</p>'
    return html + "</article>"


def render_story_shell(template_html, story, origin=CANONICAL_ORIGIN):
    if story:
        meta = story_meta(story, origin)
    else:
        meta = {
            "title": "Story not found — wordds.",
            "headline": "Story not found",
            "description": "This story is unavailable on wordds.",
            "summary": "",
            "image": "",
            "url": f"{origin}/app",
            "published": None,
        }
    html = str(template_html or "")
    html = re.sub(
        r"<title>[^<]*</title>",
        f"<title>{escape_html(meta['title'])}</title>",
        html,
        count=1,
    )
    description_tag = f'<meta name="description" content="{escape_html(meta["description"])}">'
    if re.search(r'<meta\s+name="description"[^>]*>', html):
        html = re.sub(r'<meta\s+name="description"[^>]*>', description_tag, html, count=1)

    html = re.sub(r'<meta\s+property="og:[^>]*>\s*', "", html)
    html = re.sub(r'<meta\s+name="twitter:[^>]*>\s*', "", html)
    html = re.sub(r'<link\s+rel="canonical"[^>]*>\s*', "", html)

    tags = [
        f'<link rel="canonical" href="{escape_html(meta["url"])}">',
        '<meta property="og:type" content="article">',
        f'<meta property="og:title" content="{escape_html(meta["title"])}">',
        f'<meta property="og:description" content="{escape_html(meta["description"])}">',
        f'<meta property="og:url" content="{escape_html(meta["url"])}">',
    ]
    if meta["image"]:
        tags.append(f'<meta property="og:image" content="{escape_html(meta["image"])}">')
    if meta["published"]:
        tags.append(
            f'<meta property="article:published_time" content="{escape_html(meta["published"])}">'
        )
    tags.extend(
        [
            f'<meta name="twitter:card" content="{"summary_large_image" if meta["image"] else "summary"}">',
            f'<meta name="twitter:title" content="{escape_html(meta["title"])}">',
            f'<meta name="twitter:description" content="{escape_html(meta["description"])}">',
        ]
    )
    if meta["image"]:
        tags.append(f'<meta name="twitter:image" content="{escape_html(meta["image"])}">')

    insert = "\n".join(tags) + "\n"
    html = html.replace("</head>", f"{insert}</head>", 1) if "</head>" in html else insert + html

    html = re.sub(
        r'(<main\s+id="app"[^>]*>)[\s\S]*?(</main>)',
        lambda m: m.group(1) + prerender_main(story) + m.group(2),
        html,
        count=1,
    )
    return html


def render_sitemap(origin, rows):
    base = str(origin or CANONICAL_ORIGIN).rstrip("/")
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        f"  <url><loc>{escape_html(base)}/app</loc></url>",
    ]
    for row in rows or []:
        try:
            story_id = int(row.get("id"))
        except (TypeError, ValueError, AttributeError):
            continue
        match = re.match(r"^(\d{4}-\d{2}-\d{2})", str(row.get("d") or row.get("date") or ""))
        lastmod = f"<lastmod>{match.group(1)}</lastmod>" if match else ""
        lines.append(
            f"  <url><loc>{escape_html(base)}{story_path(story_id)}</loc>{lastmod}</url>"
        )
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"
