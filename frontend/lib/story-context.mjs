function escapeHtml(value) {
  return String(value == null ? "" : value)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function escapeRegExp(value) {
  return String(value).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function findTermRange(text, term) {
  const pattern = new RegExp("(^|[^\\p{L}\\p{N}_])(" + escapeRegExp(term) + ")(?=$|[^\\p{L}\\p{N}_])", "iu");
  const match = pattern.exec(text);
  if (!match) return null;
  const start = match.index + match[1].length;
  return { start, end: start + match[2].length, term: match[2], definition: "" };
}

export function renderSummaryHtml(summary, glossary) {
  const text = String(summary == null ? "" : summary);
  if (!Array.isArray(glossary) || glossary.length === 0) return escapeHtml(text);
  const ranges = [];
  glossary.slice(0, 3).forEach((item, index) => {
    if (!item || typeof item.term !== "string" || typeof item.definition !== "string" ||
        !item.term.trim() || !item.definition.trim()) return;
    const range = findTermRange(text, item.term.trim());
    if (range) ranges.push({ ...range, definition: item.definition.trim(), index });
  });
  ranges.sort((a, b) => a.start - b.start || (b.end - b.start) - (a.end - a.start));
  const selected = [];
  for (const range of ranges) {
    if (selected.some((item) => range.start < item.end && range.end > item.start)) continue;
    selected.push(range);
  }
  if (!selected.length) return escapeHtml(text);
  let html = "", cursor = 0;
  for (const range of selected) {
    html += escapeHtml(text.slice(cursor, range.start));
    html += '<button class="glossary-term" type="button" aria-expanded="false" aria-label="Define ' +
      escapeHtml(range.term) + '" data-glossary-index="' + range.index + '">' +
      escapeHtml(range.term) + '<span class="glossary-popover" role="tooltip" hidden>' +
      escapeHtml(range.definition) + '</span></button>';
    cursor = range.end;
  }
  return html + escapeHtml(text.slice(cursor));
}

export function setGlossaryOpen(button, open) {
  if (!button) return;
  button.setAttribute("aria-expanded", open ? "true" : "false");
  const popover = button.querySelector(".glossary-popover");
  if (popover) popover.hidden = !open;
}

export function closeGlossaryTerms(root) {
  if (!root || typeof root.querySelectorAll !== "function") return;
  root.querySelectorAll(".glossary-term[aria-expanded='true']").forEach((button) => setGlossaryOpen(button, false));
}

export function toggleGlossaryTerm(button, root) {
  if (!button) return;
  const open = button.getAttribute("aria-expanded") !== "true";
  closeGlossaryTerms(root);
  setGlossaryOpen(button, open);
}

export function renderWhyItMattersHtml(value) {
  const text = String(value == null ? "" : value).trim();
  if (!text) return "";
  return '<p class="why-it-matters"><span class="why-label">Why it matters:</span> <span>' +
    escapeHtml(text) + '</span></p>';
}
