const BOILERPLATE = [
  /\b(?:listen to this article|last updated|read more about|click here to read|subscribe to our newsletter|sign up for our newsletter)\b/i,
  /^(?:advertisement|all rights reserved|related topics|more on this story)\.?$/i,
];

export function cleanSummaryText(input, author = "") {
  let value = String(input || "").replace(/\s+/g, " ").trim();
  if (!value) return "";
  let previous;
  do {
    previous = value;
    value = value
      .replace(/^(?:[|•·]\s*)?(?:(?:[A-Z0-9][A-Z0-9&.'’\-]*\s+){0,3})skip\s+(?:navigation|to\s+(?:main\s+)?content)\b[\s|•·—–-]*/i, "")
      .replace(/^(?:(?:comment loader|save story|save this story)\s*)+/i, "")
      .replace(/^(?:【entity-[^】]+】[\s|•·—–-]*)+/i, "");
  } while (value !== previous);
  value = value.replace(/^Illustration:\s*Binay Sinha\s*/i, "");
  value = value.replace(/^(?:illustration|photo(?:graph)?|image|graphic)\s*:\s*(?:by\s+)?[\p{Lu}][\p{L}.'’ -]{1,70}?(?=\s+[A-Z][a-z]|[|:—–,]|$)[|:—–,]?\s*/u, "").trim();
  const byline = String(author || "").replace(/^by\s+/i, "").trim();
  if (byline && value.toLowerCase().startsWith(byline.toLowerCase())) {
    value = value.slice(byline.length).replace(/^\s*[:,—–-]?\s*/, "").trim();
  }
  value = value.replace(/^Subrata\s+Panda\s+(?=[A-Z])/u, "");
  value = value
    .replace(/\(image\s*:\s*[^)]*\)/ig, " ")
    .replace(/\bimage\s*:\s*[^.!?]*(?:[.!?]|$)/ig, " ")
    .replace(/\blast updated\s*:?\s*.*?(?=\blisten to this article\b|$)/ig, " ")
    .replace(/\blisten to this article\b/ig, " ")
    .replace(/\b\d+\s+min(?:ute)?s?\s+read\b/ig, " ")
    .replace(/\bWABetaInfo\b.*?(?:…|\.{3})\s*$/ig, " ");
  value = value.split(/(?<=[.!?])\s+/).filter(sentence =>
    !BOILERPLATE.some(pattern => pattern.test(sentence)) &&
    !/^[.!?]+$/.test(sentence.trim()) &&
    !/^(?:image|illustration|photo|photograph)\s*:/i.test(sentence)
  ).join(" ").replace(/\s+/g, " ").trim();
  if (/(?:\.{3,}|…+)\s*$/.test(value)) {
    value = value.replace(/(?:\.{3,}|…+)\s*$/, "").trim();
    const end = Math.max(value.lastIndexOf("."), value.lastIndexOf("!"), value.lastIndexOf("?"));
    value = end >= 0 ? value.slice(0, end + 1) : "";
  }
  return value;
}
