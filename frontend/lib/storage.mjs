// Pure storage helpers — no localStorage in the module itself.
export const MAX_READ_IDS = 2000;

export function applyReadIdCap(ids) {
  return [...ids].slice(-MAX_READ_IDS);
}
