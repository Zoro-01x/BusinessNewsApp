const COLLECTOR_URL = "https://wordds-measurement-production.schristiann85.workers.dev/events";
const STORAGE_KEY = "wordds.measurement.visitor.v1";
const MAX_BATCH = 50;

let observer = null;
let pending = new Set();
let sentForView = false;

function visitorId() {
  try {
    let id = localStorage.getItem(STORAGE_KEY);
    if (!id) {
      id = crypto.randomUUID();
      localStorage.setItem(STORAGE_KEY, id);
    }
    return id;
  } catch {
    return null;
  }
}

function beacon(events) {
  const id = visitorId();
  if (!id || !events.length || typeof navigator.sendBeacon !== "function") return false;
  try {
    const body = new Blob([JSON.stringify({visitor_id: id, events})], {type: "text/plain;charset=UTF-8"});
    return navigator.sendBeacon(COLLECTOR_URL, body);
  } catch {
    return false;
  }
}

export function flushFeedImpressions() {
  if (observer) observer.disconnect();
  observer = null;
  if (sentForView || pending.size === 0) return;
  sentForView = true;
  const events = [...pending].slice(0, MAX_BATCH).map(story_id => ({event_type: "impression", story_id}));
  pending.clear();
  beacon(events);
}

export function startFeedMeasurement() {
  flushFeedImpressions();
  pending = new Set();
  sentForView = false;
  if (!("IntersectionObserver" in window)) return;
  observer = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (entry.isIntersecting && entry.intersectionRatio >= 0.5) {
        const storyId = Number(entry.target.dataset.story);
        if (Number.isSafeInteger(storyId) && storyId > 0) pending.add(storyId);
      }
    }
  }, {threshold: [0.5]});
  document.querySelectorAll("#feedRows .story-row[data-story]").forEach(node => observer.observe(node));
}

export function trackStoryOpen(storyId) {
  const id = Number(storyId);
  if (!Number.isSafeInteger(id) || id <= 0) return;
  beacon([{event_type: "story_open", story_id: id}]);
}

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") flushFeedImpressions();
});
window.addEventListener("pagehide", flushFeedImpressions);
