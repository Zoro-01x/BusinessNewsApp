// Pure map/graph building — no DOM, no fetch, no clock reads.
// The same input always produces byte-identical output: every ordering is
// decided by an explicit rule and every tie is broken by story id.

import { parseStoryDate } from "./date.mjs";
import { themeEntries, buildTermThemes, candidateTerms, entityTermExclusions } from "./entity.mjs";

// A theme held by every matched story weighs 1; a theme held by one story in
// the set weighs the size of the set. Link strength is the sum of the weights
// of the themes two stories share, so a broad theme cannot hold a link up on
// its own and a rare theme can.
export const MIN_LINK_STRENGTH = 3;

// A story keeps at most this many story-to-story links.
export const MAX_LINKS_PER_STORY = 3;

// How many stories the map shows.
export const DEFAULT_MAX_NODES = 30;

// The centre of the map is the searched entity, not a story.
export const ENTITY_NODE_ID = "entity";

// Relevance tier of a matched story, by the field its match came from:
// a headline match is a stronger signal than a summary-only match.
export const FIELD_RELEVANCE = { headline: 0, summary_60: 1 };
const UNKNOWN_RELEVANCE = 2;

const round = (value) => Math.round(value * 100) / 100;

function storyOf(item) {
  return item && item.story ? item.story : item;
}

function relevanceOf(item) {
  const reason = item && item.matchReason;
  if (!reason || !reason.field) return UNKNOWN_RELEVANCE;
  const tier = FIELD_RELEVANCE[reason.field];
  return tier === undefined ? UNKNOWN_RELEVANCE : tier;
}

function dateOf(item) {
  const story = storyOf(item);
  return parseStoryDate(story.published_at || story.created_at);
}

/**
 * The rule for which stories are shown, and in which order:
 *   1. top term clusters first — a story holding at least one hub term ranks
 *      above every story without one; among hub stories the higher
 *      best hub score (matchedCount x ln(lift)) wins (termScoreOf)
 *   2. relevance of the match field, ascending (headline match, then summary-only, then unknown)
 *   3. recency, descending (later date first; a story without a parsable date goes last)
 *   4. story id, ascending
 */
function compareItems(a, b, termScoreOf) {
  const ta = termScoreOf(a);
  const tb = termScoreOf(b);
  const aHasTerm = ta > 0;
  const bHasTerm = tb > 0;
  if (aHasTerm !== bHasTerm) return aHasTerm ? -1 : 1;
  if (ta !== tb) return tb - ta;
  const byRelevance = relevanceOf(a) - relevanceOf(b);
  if (byRelevance !== 0) return byRelevance;
  const da = dateOf(a);
  const db = dateOf(b);
  if (da && db) {
    const byRecency = db.getTime() - da.getTime();
    if (byRecency !== 0) return byRecency;
  } else if (da) {
    return -1;
  } else if (db) {
    return 1;
  }
  return storyOf(a).id - storyOf(b).id;
}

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
 * Build a deterministic radial map of matched stories around the searched entity.
 *
 * Centre: the entity node (the search term and the matched count), never a story.
 * Shown stories: the first `maxNodes` of the shown-30 rule documented on
 * compareItems: top term clusters first, then match-field relevance, then
 * recency via parseStoryDate, then story id.
 * Term themes (STEP 1): built over the whole matched set from the full
 * `corpus` passed in options; the top hubs weight the shown order and the
 * links. With no corpus, term themes are empty and the map is taxonomy-only.
 * Theme weight: matchedCount / numberOfMatchedStoriesHoldingTheTheme.
 * Story links: shared hub terms first, shared taxonomy themes second; the
 * strength is the sum of the shared term idfs plus the shared theme
 * weights, and every link carries a reason. Per story, candidate links
 * sort by (has a shared hub term, term strength, taxonomy strength, other
 * story id), so a term link always outranks a taxonomy-only link in the
 * top MAX_LINKS_PER_STORY. The minimum-strength rule applies within each
 * tier: a term link needs term strength >= MIN_LINK_STRENGTH, a
 * taxonomy-only link needs taxonomy strength >= MIN_LINK_STRENGTH. A link
 * survives only if it is inside the top MAX_LINKS_PER_STORY of BOTH of its
 * stories, so no node exceeds the cap.
 * Entity links: every shown story links to the entity; they are structural and
 * are not subject to the minimum strength.
 */
export function buildGraph(matched, options = {}) {
  const {
    maxNodes = DEFAULT_MAX_NODES,
    entity = {},
    corpus = [],
    centerX = 400,
    centerY = 300,
    ringRadius = 120,
    ringSize = 8,
  } = options;

  const items = Array.isArray(matched) ? matched : [];
  const total = items.length;

  // Term themes over the whole matched set, rarity from the full corpus.
  const entityTerm = entity.term || "";
  const entityAliases = entity.aliases || options.aliases || [];
  const exclusions = entityTermExclusions({ term: entityTerm, aliases: entityAliases });
  const termThemes = buildTermThemes(items, { corpus, term: entityTerm, aliases: entityAliases });
  const hubIdfOf = new Map(termThemes.hubs.map((hub) => [hub.term, hub.idf]));
  const hubScoreOf = new Map(termThemes.hubs.map((hub) => [hub.term, hub.score]));
  const storyHubTerms = new Map();
  for (const item of items) {
    const story = storyOf(item);
    const own = candidateTerms(story, exclusions);
    storyHubTerms.set(story.id, [...own].filter((t) => hubIdfOf.has(t)));
  }
  const termScoreOf = (item) => {
    const hubs = storyHubTerms.get(storyOf(item).id) || [];
    return hubs.reduce((max, t) => Math.max(max, hubScoreOf.get(t)), 0);
  };

  // Theme rarity over the whole matched set - the denominator is every matched
  // story, not only the ones that end up on the map. A theme is counted once
  // per story, even when the same slug appears in two fields of that story.
  const themeCounts = new Map();
  for (const item of items) {
    const slugs = new Set(themeEntries(storyOf(item)).map((entry) => entry.slug));
    for (const slug of slugs) {
      themeCounts.set(slug, (themeCounts.get(slug) || 0) + 1);
    }
  }
  const weightOf = (slug) => {
    const count = themeCounts.get(slug);
    if (!count || !total) return 0;
    return total / count;
  };

  const ordered = [...items].sort((a, b) => compareItems(a, b, termScoreOf));
  const selected = ordered.slice(0, maxNodes);
  const selectedIds = new Set(selected.map((item) => storyOf(item).id));

  // Candidate story-to-story links among the shown stories: shared hub
  // terms first, shared taxonomy themes second.
  const candidates = [];
  for (let i = 0; i < selected.length; i++) {
    for (let j = i + 1; j < selected.length; j++) {
      const a = storyOf(selected[i]);
      const b = storyOf(selected[j]);
      const aHubs = storyHubTerms.get(a.id) || [];
      const bHubSet = new Set(storyHubTerms.get(b.id) || []);
      const sharedTerms = aHubs.filter((t) => bHubSet.has(t)).sort();
      const shared = sharedThemes(a, b);
      if (!sharedTerms.length && !shared.length) continue;
      const termStrength = sharedTerms.reduce((sum, t) => sum + hubIdfOf.get(t), 0);
      const taxonomyStrength = shared.reduce((sum, entry) => sum + weightOf(entry.slug), 0);
      const strength = termStrength + taxonomyStrength;
      // Minimum strength within each tier.
      const passesTermTier = sharedTerms.length > 0 && termStrength >= MIN_LINK_STRENGTH;
      const passesTaxonomyTier = taxonomyStrength >= MIN_LINK_STRENGTH;
      if (!passesTermTier && !passesTaxonomyTier) continue;
      const reasonParts = [];
      if (sharedTerms.length) {
        reasonParts.push("both mention " + sharedTerms.map((t) => `'${t}'`).join(", "));
      }
      if (shared.length) {
        reasonParts.push(`shared ${shared[0].field}: ${shared[0].slug}`);
      }
      candidates.push({
        source: a.id,
        target: b.id,
        kind: "story",
        strength: round(strength),
        termStrength: round(termStrength),
        taxonomyStrength: round(taxonomyStrength),
        shared: shared.map((entry) => entry.slug),
        sharedTerms,
        reason: reasonParts.join("; "),
      });
    }
  }

  // Keep only the strongest links of each story, and only when the link is
  // inside the top MAX_LINKS_PER_STORY of both of its stories.
  const strongestOf = new Map();
  for (const candidate of candidates) {
    for (const [nodeId, otherId] of [[candidate.source, candidate.target], [candidate.target, candidate.source]]) {
      if (!strongestOf.has(nodeId)) strongestOf.set(nodeId, []);
      strongestOf.get(nodeId).push({ candidate, otherId });
    }
  }
  const topFor = new Map();
  for (const [nodeId, list] of strongestOf) {
    // Tier order: shared hub term first, then term strength, then
    // taxonomy strength, then other story id.
    list.sort((x, y) =>
      (y.candidate.sharedTerms.length > 0) - (x.candidate.sharedTerms.length > 0)
      || y.candidate.termStrength - x.candidate.termStrength
      || y.candidate.taxonomyStrength - x.candidate.taxonomyStrength
      || x.otherId - y.otherId
    );
    topFor.set(nodeId, new Set(list.slice(0, MAX_LINKS_PER_STORY).map((entry) => entry.candidate)));
  }
  const storyLinks = candidates.filter((candidate) => {
    const fromSource = topFor.get(candidate.source);
    const fromTarget = topFor.get(candidate.target);
    return Boolean(fromSource && fromTarget && fromSource.has(candidate) && fromTarget.has(candidate));
  });

  // Entity links: every shown story connects to the entity.
  const entityLinks = selected.map((item) => {
    const story = storyOf(item);
    const reason = item.matchReason
      ? `matched ${item.matchReason.field}: ${item.matchReason.term}`
      : "matched";
    return {
      source: ENTITY_NODE_ID,
      target: story.id,
      kind: "entity",
      strength: 1,
      shared: [],
      reason,
    };
  });

  const degree = new Map();
  for (const link of storyLinks) {
    degree.set(link.source, (degree.get(link.source) || 0) + 1);
    degree.set(link.target, (degree.get(link.target) || 0) + 1);
  }

  const nodes = [{
    kind: "entity",
    id: ENTITY_NODE_ID,
    label: entity.term || "",
    type: entity.type || "",
    matchedCount: total,
    x: centerX,
    y: centerY,
    radius: 0,
    angle: null,
    degree: 0,
    isCenter: true,
  }];

  selected.forEach((item, index) => {
    const story = storyOf(item);
    const ring = Math.floor(index / ringSize);
    const positionInRing = index % ringSize;
    const countInRing = Math.min(ringSize, selected.length - ring * ringSize);
    const angle = (positionInRing / countInRing) * Math.PI * 2 - Math.PI / 2;
    const radius = ringRadius * (ring + 1);
    nodes.push({
      kind: "story",
      id: story.id,
      headline: story.headline || "",
      summary: story.summary_60 === undefined ? null : story.summary_60,
      source_name: story.source_name || "",
      relevance: relevanceOf(item),
      degree: degree.get(story.id) || 0,
      isCenter: false,
      x: round(centerX + radius * Math.cos(angle)),
      y: round(centerY + radius * Math.sin(angle)),
      radius: round(radius),
      angle: round(angle),
    });
  });

  const standalone = selected
    .map(storyOf)
    .filter((story) => !degree.get(story.id))
    .map((story) => ({ id: story.id, headline: story.headline || "" }))
    .sort((a, b) => a.id - b.id);

  const shown = selected.length;

  return {
    entity: nodes[0],
    nodes,
    links: [...entityLinks, ...storyLinks],
    entityLinks,
    storyLinks,
    standalone,
    standaloneIds: standalone.map((node) => node.id),
    cap: { shown, total, message: `${shown} of ${total} shown` },
    termThemes,
  };
}
