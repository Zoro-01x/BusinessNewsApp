// Pure map/graph building — no DOM, no fetch, no clock reads.
// The same input always produces byte-identical output: every ordering is
// decided by an explicit rule and every tie is broken by story id.

import { themeEntries } from "./entity.mjs";

export const DEFAULT_MAX_NODES = 30;

const round = (value) => Math.round(value * 100) / 100;

function sharedThemes(a, b) {
  const aEntries = themeEntries(a);
  const bSlugs = new Set(themeEntries(b).map((entry) => entry.slug));
  const shared = [];
  const seen = new Set();
  for (const entry of aEntries) {
    if (!bSlugs.has(entry.slug) || seen.has(entry.slug)) continue;
    seen.add(entry.slug);
    shared.push(entry);
  }
  return shared;
}

/**
 * Build a deterministic radial map of matched stories.
 *
 * Node selection: stories are ordered by link count (descending), ties broken by
 * story id (ascending), and the first `maxNodes` are kept.
 * Layout: the most connected selected story sits at the centre; the rest are
 * placed on concentric rings, most connected first, angle by position in ring.
 * Links: two stories are linked when they share a theme slug, and every link
 * carries a reason naming the shared field and slug.
 */
export function buildGraph(matched, options = {}) {
  const {
    maxNodes = DEFAULT_MAX_NODES,
    centerX = 400,
    centerY = 300,
    ringRadius = 120,
    ringSize = 8,
  } = options;

  const items = Array.isArray(matched) ? matched : [];
  const stories = items.map((item) => (item && item.story ? item.story : item)).filter(Boolean);

  // Links over the full set, then the node cap is applied.
  const allLinks = [];
  const degree = new Map();
  for (let i = 0; i < stories.length; i++) {
    for (let j = i + 1; j < stories.length; j++) {
      const a = stories[i];
      const b = stories[j];
      const shared = sharedThemes(a, b);
      if (!shared.length) continue;
      allLinks.push({
        source: a.id,
        target: b.id,
        reason: `shared ${shared[0].field}: ${shared[0].slug}`,
        shared: shared.map((entry) => entry.slug),
      });
      degree.set(a.id, (degree.get(a.id) || 0) + 1);
      degree.set(b.id, (degree.get(b.id) || 0) + 1);
    }
  }

  const selected = [...stories]
    .sort((a, b) => (degree.get(b.id) || 0) - (degree.get(a.id) || 0) || a.id - b.id)
    .slice(0, maxNodes);
  const selectedIds = new Set(selected.map((story) => story.id));
  const links = allLinks.filter((link) => selectedIds.has(link.source) && selectedIds.has(link.target));

  const selectedDegree = new Map();
  for (const link of links) {
    selectedDegree.set(link.source, (selectedDegree.get(link.source) || 0) + 1);
    selectedDegree.set(link.target, (selectedDegree.get(link.target) || 0) + 1);
  }

  const ordered = [...selected].sort(
    (a, b) => (selectedDegree.get(b.id) || 0) - (selectedDegree.get(a.id) || 0) || a.id - b.id
  );

  const nodes = [];
  if (ordered.length) {
    const center = ordered[0];
    nodes.push({
      id: center.id,
      headline: center.headline || "",
      summary: center.summary_60 === undefined ? null : center.summary_60,
      source_name: center.source_name || "",
      degree: selectedDegree.get(center.id) || 0,
      isCenter: true,
      x: centerX,
      y: centerY,
      radius: 0,
      angle: null,
    });

    const rest = ordered.slice(1);
    rest.forEach((story, index) => {
      const ring = Math.floor(index / ringSize);
      const positionInRing = index % ringSize;
      const countInRing = Math.min(ringSize, rest.length - ring * ringSize);
      const angle = (positionInRing / countInRing) * Math.PI * 2 - Math.PI / 2;
      const radius = ringRadius * (ring + 1);
      nodes.push({
        id: story.id,
        headline: story.headline || "",
        summary: story.summary_60 === undefined ? null : story.summary_60,
        source_name: story.source_name || "",
        degree: selectedDegree.get(story.id) || 0,
        isCenter: false,
        x: round(centerX + radius * Math.cos(angle)),
        y: round(centerY + radius * Math.sin(angle)),
        radius: round(radius),
        angle: round(angle),
      });
    });
  }

  const standalone = nodes
    .filter((node) => node.degree === 0)
    .map((node) => ({ id: node.id, headline: node.headline }))
    .sort((a, b) => a.id - b.id);

  const shown = nodes.length;
  const total = stories.length;

  return {
    nodes,
    links,
    standalone,
    standaloneIds: standalone.map((node) => node.id),
    cap: { shown, total, message: `${shown} of ${total} shown` },
  };
}
