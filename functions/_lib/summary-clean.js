export function stripSummaryJunk(value) {
  let text = String(value || "").replace(/[\\s\\u200B\\uFEFF]+/g, " ").trim();
  // Source-page skip links and entity annotations sometimes leak into RSS descriptions.
  // Remove these only at the beginning so legitimate mentions inside a summary survive.
  let previous;
  do {
    previous = text;
    text = text
      .replace(/^(?:skip\\s+(?:navigation|to\\s+content)\\b[\\s|•·—–-]*)+/i, "")
      .replace(/^(?:【entity-[^】]+】[\\s|•·—–-]*)+/i, "")
      .replace(/^[\\s\\u200B\\uFEFF]*[|•·]?\\s*Today\\s+News\\s+View\\s+Market\\s+Dashboard\\b[\\s|•·—–-]*/i, "")
      .replace(/^Bloomberg\\/Getty Images\\s*/i, "");
  } while (text !== previous);
  return text.trim();
}
