"use client";

import { useEffect, useRef, useState } from "react";

interface SplitResizerProps {
  /** Positive deltaX means pointer moved right. */
  onDragDelta: (deltaX: number) => void;
  /** Double-click to restore default pane width. */
  onReset: () => void;
  ariaLabel?: string;
}

/**
 * Restrained 5px hit-zone vertical drag resizer for pro workstation split panes.
 * - Hover reveals a crisp 2px optic sky hairline
 * - Drag updates live with clean global mouse/pointer cleanup
 * - Double-click immediately resets width to default
 */
export function SplitResizer({
  onDragDelta,
  onReset,
  ariaLabel = "拖拽调节栏宽，双击还原默认",
}: SplitResizerProps) {
  const [dragging, setDragging] = useState(false);
  const lastXRef = useRef<number>(0);
  const onDragRef = useRef(onDragDelta);
  onDragRef.current = onDragDelta;

  useEffect(() => {
    if (!dragging) return;

    const prevCursor = document.body.style.cursor;
    const prevSelect = document.body.style.userSelect;
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";

    const handleMove = (ev: MouseEvent) => {
      const dx = ev.clientX - lastXRef.current;
      if (dx !== 0) {
        lastXRef.current = ev.clientX;
        onDragRef.current(dx);
      }
    };

    const handleUp = () => {
      setDragging(false);
    };

    window.addEventListener("mousemove", handleMove);
    window.addEventListener("mouseup", handleUp);
    window.addEventListener("blur", handleUp);

    return () => {
      document.body.style.cursor = prevCursor;
      document.body.style.userSelect = prevSelect;
      window.removeEventListener("mousemove", handleMove);
      window.removeEventListener("mouseup", handleUp);
      window.removeEventListener("blur", handleUp);
    };
  }, [dragging]);

  return (
    <div
      role="separator"
      tabIndex={0}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === "Home") onReset();
        else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
          onDragDelta((e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 32 : 10));
        } else return;
        e.preventDefault();
      }}
      aria-orientation="vertical"
      aria-label={ariaLabel}
      data-dragging={dragging ? "true" : "false"}
      onMouseDown={(e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        lastXRef.current = e.clientX;
        setDragging(true);
      }}
      onDoubleClick={(e) => {
        e.preventDefault();
        onReset();
      }}
      className="pgc-split-handle hidden lg:block"
      title={ariaLabel}
    />
  );
}
