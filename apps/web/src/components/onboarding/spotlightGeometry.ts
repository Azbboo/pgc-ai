type Bounds = Pick<DOMRect, "left" | "top" | "right" | "bottom">;
type Size = Pick<DOMRect, "width" | "height">;
export type TourSurface = "desktop" | "mobile";

export type AnchorCandidate = {
  rect: Bounds & Size;
  visible: boolean;
  surface?: TourSurface;
};

const margin = 12;

export function visibleTarget(rect: Bounds, { width, height }: Size) {
  const left = Math.max(0, rect.left);
  const top = Math.max(0, rect.top);
  const right = Math.min(width, rect.right);
  const bottom = Math.min(height, rect.bottom);
  if (right <= left || bottom <= top) return null;
  return {
    left: Math.max(0, Math.floor(left) - 4),
    top: Math.max(0, Math.floor(top) - 4),
    right: Math.min(width, Math.ceil(right) + 4),
    bottom: Math.min(height, Math.ceil(bottom) + 4),
  };
}

/** Pick the first actually visible non-zero-box anchor in the viewport and report its surface. */
export function resolveVisibleAnchor(candidates: readonly AnchorCandidate[], viewport: Size) {
  for (const item of candidates) {
    if (!item.visible || item.rect.width <= 0 || item.rect.height <= 0) continue;
    const frame = visibleTarget(item.rect, viewport);
    if (frame) {
      return { frame, surface: (item.surface ?? "desktop") as TourSurface };
    }
  }
  return {
    frame: null,
    surface: (viewport.width < 768 ? "mobile" : "desktop") as TourSurface,
  };
}

export function placeCard(rect: Bounds | null, card: Size, viewport: Size) {
  const maxX = viewport.width - margin - card.width;
  const maxY = viewport.height - margin - card.height;
  const clamp = (v: number, max: number) => Math.max(margin, Math.min(max, Math.round(v)));
  if (rect) {
    const x = clamp((rect.left + rect.right - card.width) / 2, maxX);
    const y = clamp((rect.top + rect.bottom - card.height) / 2, maxY);
    if (rect.bottom + margin <= maxY) return { left: x, top: rect.bottom + margin };
    if (rect.top - margin - card.height >= margin) return { left: x, top: rect.top - margin - card.height };
    if (rect.left - margin - card.width >= margin) return { left: rect.left - margin - card.width, top: y };
    if (rect.right + margin <= maxX) return { left: rect.right + margin, top: y };
  }
  return {
    left: clamp((viewport.width - card.width) / 2, maxX),
    top: clamp((viewport.height - card.height) / 2, maxY),
  };
}
