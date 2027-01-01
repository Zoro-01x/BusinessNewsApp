// Server-rendered story pages (Phase 4): canonical /story/{id} URLs with
// story-specific meta tags and the headline + summary in the initial HTML
// so crawlers and social unfurlers see real content, while the SPA shell
// hydrates over it. Pure helpers only — the request wiring lives in
// functions/[[path]].js and the Python mirror is backend/story_ssr.py.

export const CANONICAL_ORIGIN = "https://wordds.pages.dev";

export function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function storyPath(id) {
  return `/story/${Number(id)}`;
}

// Accepts /story/123, /story/123/, and /story/123-some-slug. Returns the
// numeric id as a string, or null for anything else (including /stories/).
export function parseStoryPath(pathname) {
  const m = String(pathname || "").match(/^\/story\/(\d+)(?:-[^/]*)?\/?$/);
  return m ? m[1] : null;
}

export function upgradeImageHttps(url) {
  const value = String(url || "").trim();
  if (/^http:\/\//i.test(value)) return "https://" + value.slice(7);
  return /^https:\/\//i.test(value) ? value : "";
}

function truncateDescription(text, limit = 200) {
  const value = String(text || "").replace(/\s+/g, " ").trim();
  if (value.length <= limit) return value;
  const cut = value.slice(0, limit);
  const lastSpace = cut.lastIndexOf(" ");
  return (lastSpace > limit * 0.6 ? cut.slice(0, lastSpace) : cut).trim();
}

export function storyMeta(story, origin = CANONICAL_ORIGIN) {
  const headline = String(story?.headline || "").trim() || "wordds.";
  const summary = String(story?.summary_60 || "").replace(/\s+/g, " ").trim();
  const description =
    truncateDescription(summary) || `${headline} — business news in 60 wordds.`;
  const image = upgradeImageHttps(story?.image_url);
  const published = String(story?.published_at || story?.created_at || "").trim();
  return {
    title: `${headline} — wordds.`,
    headline,
    description,
    summary,
    image,
    url: `${origin}${storyPath(story.id)}`,
    published: published || null,
  };
}

function dateLabel(story) {
  const raw = String(story?.published_at || story?.created_at || "").trim();
  const m = raw.match(/^(\d{4}-\d{2}-\d{2})/);
  return m ? m[1] : "";
}

// Replace the app shell's <main> placeholder with the real story content.
// The SPA re-renders #app on boot, so this markup is only what crawlers,
// unfurlers, and no-JS readers see — but it must be the actual story text.
export function prerenderMain(story) {
  if (!story) {
    return `<article class="ssr-story"><h1>Story not found</h1><p>This story is unavailable.</p></article>`;
  }
  const meta = storyMeta(story);
  const byline = [story.source_name, dateLabel(story)].filter(Boolean).join(" · ");
  const summaryText = meta.summary || meta.description;
  return (
    `<article class="ssr-story"><h1>${escapeHtml(meta.headline)}</h1>` +
    `<p>${escapeHtml(summaryText)}</p>` +
    (byline ? `<p class="ssr-story-meta">${escapeHtml(byline)}</p>` : "") +
    `</article>`
  );
}

// Inject story-specific <title>/meta/canonical into the shell template and
// swap the loading placeholder for prerendered story content.
export function renderStoryShell(templateHtml, story, origin = CANONICAL_ORIGIN) {
  const meta = story
    ? storyMeta(story, origin)
    : {
        title: "Story not found — wordds.",
        headline: "Story not found",
        description: "This story is unavailable on wordds.",
        summary: "",
        image: "",
        url: `${origin}/app`,
        published: null,
      };
  let html = String(templateHtml || "");

  html = html.replace(/<title>[^<]*<\/title>/, `<title>${escapeHtml(meta.title)}</title>`);

  const descriptionTag = `<meta name="description" content="${escapeHtml(meta.description)}">`;
  if (/<meta\s+name="description"[^>]*>/.test(html)) {
    html = html.replace(/<meta\s+name="description"[^>]*>/, descriptionTag);
  }

  // Drop any shell-default social/canonical tags; story tags are inserted fresh.
  html = html
    .replace(/<meta\s+property="og:[^>]*>\s*/g, "")
    .replace(/<meta\s+name="twitter:[^>]*>\s*/g, "")
    .replace(/<link\s+rel="canonical"[^>]*>\s*/g, "");

  const tags = [
    `<link rel="canonical" href="${escapeHtml(meta.url)}">`,
    `<meta property="og:type" content="article">`,
    `<meta property="og:title" content="${escapeHtml(meta.title)}">`,
    `<meta property="og:description" content="${escapeHtml(meta.description)}">`,
    `<meta property="og:url" content="${escapeHtml(meta.url)}">`,
  ];
  if (meta.image) tags.push(`<meta property="og:image" content="${escapeHtml(meta.image)}">`);
  if (meta.published) {
    tags.push(`<meta property="article:published_time" content="${escapeHtml(meta.published)}">`);
  }
  tags.push(
    `<meta name="twitter:card" content="${meta.image ? "summary_large_image" : "summary"}">`,
    `<meta name="twitter:title" content="${escapeHtml(meta.title)}">`,
    `<meta name="twitter:description" content="${escapeHtml(meta.description)}">`,
  );
  if (meta.image) tags.push(`<meta name="twitter:image" content="${escapeHtml(meta.image)}">`);

  const insert = tags.join("\n") + "\n";
  html = /<\/head>/.test(html) ? html.replace("</head>", `${insert}</head>`) : insert + html;

  const main = prerenderMain(story);
  html = html.replace(
    /(<main\s+id="app"[^>]*>)[\s\S]*?(<\/main>)/,
    `$1${main}$2`,
  );
  return html;
}

export function renderSitemap(origin, rows) {
  const base = String(origin || CANONICAL_ORIGIN).replace(/\/$/, "");
  const lines = [
    `<?xml version="1.0" encoding="UTF-8"?>`,
    `<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">`,
    `  <url><loc>${escapeHtml(base)}/app</loc></url>`,
    `  <url><loc>${escapeHtml(base)}/about</loc></url>`,
  ];
  for (const row of rows || []) {
    const id = Number(row?.id);
    if (!Number.isFinite(id)) continue;
    const day = String(row?.d || row?.date || "").match(/^(\d{4}-\d{2}-\d{2})/)?.[1];
    const lastmod = day ? `<lastmod>${day}</lastmod>` : "";
    lines.push(`  <url><loc>${escapeHtml(base)}${storyPath(id)}</loc>${lastmod}</url>`);
  }
  lines.push(`</urlset>`);
  return lines.join("\n") + "\n";
}

// Minimal shell used only if the static template asset cannot be fetched.
export const FALLBACK_TEMPLATE = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>wordds. — Business news in 60 wordds</title>
<meta name="description" content="Business news in 60 wordds. Updated automatically for busy people.">
</head>
<body>
<main id="app" class="app-main" tabindex="-1"><p class="loading">Loading stories…</p></main>
</body>
</html>
`;
