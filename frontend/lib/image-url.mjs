// Display-size rewriting for remote story images.
//
// Feed thumbnails render at ~88-124px and the detail hero at ~132-220px, but
// RSS/OG image URLs often carry width parameters for much larger renditions
// (median ~696 KB served into an 88px box in the Dec 30 audit). When an image
// URL already exposes a `w`/`width` query parameter, rewrite it down to the
// display target; never upscale a smaller rendition and never touch URLs
// without a width parameter (the CDN has no sizing knob we know of).

const WIDTH_PARAMS = ["w", "width"];

function clampTarget(targetWidth) {
  const target = Math.round(Number(targetWidth));
  return Number.isFinite(target) && target > 0 ? target : null;
}

function httpsUpgrade(raw) {
  return raw.startsWith("http://") ? "https://" + raw.slice(7) : raw;
}

export function sizedImage(imageUrl, targetWidth) {
  const raw = httpsUpgrade(String(imageUrl || ""));
  const target = clampTarget(targetWidth);
  if (!raw || !target) return raw;
  try {
    const url = new URL(raw);
    for (const name of WIDTH_PARAMS) {
      const value = url.searchParams.get(name);
      if (value !== null && /^\d+$/.test(value.trim())) {
        const next = Math.min(Number(value), target);
        if (next !== Number(value)) url.searchParams.set(name, String(next));
        return url.toString();
      }
    }
    return raw;
  } catch {
    // Relative URL: rewrite the first numeric w=/width= parameter in place.
    return raw.replace(/([?&](?:w|width)=)(\d+)/i, (match, prefix, value) => {
      const next = Math.min(Number(value), target);
      return next === Number(value) ? match : prefix + String(next);
    });
  }
}

export function imageSrcSet(imageUrl, widths = [176, 352]) {
  const raw = httpsUpgrade(String(imageUrl || ""));
  if (!raw) return "";
  const parts = [];
  for (const width of widths) {
    const sized = sizedImage(raw, width);
    if (sized) parts.push(`${sized} ${width}w`);
  }
  return parts.join(", ");
}
