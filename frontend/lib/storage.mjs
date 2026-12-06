// Pure storage helpers - no localStorage in the module itself.
export const MAX_READ_IDS = 2000;

export function applyReadIdCap(ids) {
  return [...ids].slice(-MAX_READ_IDS);
}

export function markGroupRead(readIds, storyIds) {
  const newReads = storyIds.filter(id => !readIds.has(id));
  if (newReads.length === 0) return;
  const combined = [...readIds, ...newReads];
  readIds.clear();
  combined.slice(-MAX_READ_IDS).forEach(id => readIds.add(id));
}
