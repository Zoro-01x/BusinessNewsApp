// Pure storage helpers - no localStorage in the module itself.
export const MAX_READ_IDS = 2000;

export function applyReadIdCap(ids) {
  return [...ids].slice(-MAX_READ_IDS);
}

export function markGroupRead(readIds, storyIds) {
  const newReads = storyIds.filter(id => !readIds.has(id));
  if (newReads.length === 0) return new Set(readIds);
  const combined = Array.from(readIds).concat(newReads);
  const start = Math.max(combined.length - MAX_READ_IDS, 0);
  const result = new Set();
  for (let i = start; i < combined.length; i++) {
    result.add(combined[i]);
  }
  return result;
}
