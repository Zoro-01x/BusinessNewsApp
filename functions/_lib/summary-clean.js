export function stripSummaryJunk(value) {
  let text = String(value || "").replace(/\s+/g, " ").trim();
  text = text.replace(/^[\s\u200B\uFEFF]*[|•·]?\s*Today\s+News\s+View\s+Market\s+Dashboard\b[\s|•·—–-]*/i, "");
  text = text.replace(/^Bloomberg\/Getty Images\s*/i, "");
  return text.trim();
}
