function linear(c) {
  c = c / 255;
  return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
}
function luminance(hex) {
  const h = hex.replace("#", "");
  const r = parseInt(h.substr(0, 2), 16);
  const g = parseInt(h.substr(2, 2), 16);
  const b = parseInt(h.substr(4, 2), 16);
  return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b);
}
function contrast(a, b) {
  const la = luminance(a), lb = luminance(b);
  const l1 = Math.max(la, lb), l2 = Math.min(la, lb);
  return (l1 + 0.05) / (l2 + 0.05);
}
const themes = {
  light: { bg: "#FAFAF8", surface: "#FFFFFF", ink: "#111418", secondary: "#5B6470", tertiary: "#6B7280", accent: "#0B5FFF" },
  dark:  { bg: "#0E1013", surface: "#15181C", ink: "#ECEEF1", secondary: "#A3ABB7", tertiary: "#8B93A0", accent: "#5B8CFF" },
};
for (const [name, c] of Object.entries(themes)) {
  console.log("=== " + name + " ===");
  console.log("headline   ink on surface     : " + contrast(c.ink, c.surface).toFixed(2) + ":1  (large text AA needs 3:1)");
  console.log("excerpt    secondary on surface: " + contrast(c.secondary, c.surface).toFixed(2) + ":1  (normal text AA needs 4.5:1)");
  console.log("meta line  tertiary on surface: " + contrast(c.tertiary, c.surface).toFixed(2) + ":1  (normal text AA needs 4.5:1)");
  console.log("chip text  ink on surface     : " + contrast(c.ink, c.surface).toFixed(2) + ":1  (normal text AA needs 4.5:1)");
}

const overlay = { surface: "#2c2c2e", text: "#f5f5f7" };
const overlayRatio = contrast(overlay.text, overlay.surface);
console.log("overlay text on drawer/sheet: " + overlayRatio.toFixed(2) + ":1 (normal text AA needs 4.5:1)");
if (overlayRatio < 4.5) process.exitCode = 1;

// Batch 1: verify the shipped dark-theme tokens in styles.css meet AA contrast.
import { readFileSync } from "node:fs";
const cssText = readFileSync(new URL("../styles.css", import.meta.url), "utf8");
const darkBlock = cssText.match(/:root\[data-theme="dark"\]\{([^}]*)\}/)?.[1] || "";
const darkToken = name => darkBlock.match(new RegExp(name + ":([^;}]+)"))?.[1].trim();
const darkBg = darkToken("--white"), darkInk = darkToken("--ink"), darkMuted = darkToken("--muted"), darkDot = darkToken("--dot");
if (!darkBg || !darkInk || !darkMuted || !darkDot) {
  console.log("dark theme token block missing or incomplete in styles.css");
  process.exitCode = 1;
} else {
  for (const [label, fg] of [["ink on bg", darkInk], ["muted on bg", darkMuted], ["dot on bg", darkDot]]) {
    const ratio = contrast(fg, darkBg);
    console.log("dark theme " + label + ": " + ratio.toFixed(2) + ":1 (normal text AA needs 4.5:1)");
    if (ratio < 4.5) process.exitCode = 1;
  }
}

