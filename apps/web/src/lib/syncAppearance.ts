import type { ColorScheme, OpticTheme, VisualStyle } from "@/types/core";

let pendingFrame: number | undefined;

/** Apply persisted preferences, system changes and manual choices before the next paint. */
export function syncAppearance(theme?: OpticTheme, style?: VisualStyle, scheme?: ColorScheme) {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  const changes = [
    ["data-optic", theme],
    ["data-style", style],
    ["data-color-scheme", scheme],
  ] as const;
  if (!changes.some(([key, value]) => value && root.getAttribute(key) !== value)) return;

  root.setAttribute("data-theme-switching", "true");
  for (const [key, value] of changes) {
    if (value) root.setAttribute(key, value);
  }
  void root.offsetHeight;
  const finish = () => {
    root.removeAttribute("data-theme-switching");
    pendingFrame = undefined;
  };
  if (typeof requestAnimationFrame === "undefined") return finish();
  if (pendingFrame !== undefined) cancelAnimationFrame(pendingFrame);
  pendingFrame = requestAnimationFrame(() => {
    pendingFrame = requestAnimationFrame(finish);
  });
}
