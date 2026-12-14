import { paths } from "./brandPaths";
import { useId, type SVGProps } from "react";

export interface PgcBrandMarkProps extends Omit<SVGProps<SVGSVGElement>, "width" | "height"> {
  size?: number;
  monochrome?: boolean;
  title?: string;
}

/** Three rising tracks. Each instance owns its gradient, including in dialogs. */
export function PgcBrandMark({
  size = 24,
  monochrome = false,
  title,
  className,
  ...svgProps
}: PgcBrandMarkProps) {
  const gradient = useId();
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox="0 0 38 30"
      fill={monochrome ? "var(--ink-1)" : `url(#${gradient})`}
      role={title ? "img" : undefined}
      aria-hidden={title ? undefined : true}
      aria-label={title}
      className={className}
      {...svgProps}
    >
      {title && <title>{title}</title>}
      {!monochrome && (
        <defs>
          <linearGradient id={gradient} x1="0" y1=".8" x2=".95" y2=".2">
            <stop stopColor="var(--brand-start)" />
            <stop offset=".55" stopColor="var(--brand-mid)" />
            <stop offset="1" stopColor="var(--brand-end)" />
          </linearGradient>
        </defs>
      )}
      <path d={paths[0]} />
      <path d={paths[1]} />
    </svg>
  );
}

export interface PgcBrandBadgeProps {
  size?: "sm" | "md" | "lg";
  className?: string;
}

const BADGE_SIZE_MAP = { sm: 24, md: 28, lg: 32 } as const;

export function PgcBrandBadge({ size = "sm", className = "" }: PgcBrandBadgeProps) {
  return (
    <span className={`inline-flex shrink-0 items-center justify-center ${className}`.trim()}>
      <PgcBrandMark size={BADGE_SIZE_MAP[size]} />
    </span>
  );
}
