import {
  BRAND_P_APEX_PATH, BRAND_P_STEM_PATH, BRAND_P_FACET_PATH, BRAND_P_LOOP_PATH,
  BRAND_VIEWBOX, brandStemAxis, brandLoopAxis,
} from "./brandPaths";
import { useId, type SVGProps } from "react";

export interface PgcBrandMarkProps extends Omit<SVGProps<SVGSVGElement>, "width" | "height"> {
  size?: number;
  monochrome?: boolean;
  title?: string;
}

/** Each instance owns both gradients, including in dialogs. */
export function PgcBrandMark({
  size = 24,
  monochrome = false,
  title,
  className,
  ...svgProps
}: PgcBrandMarkProps) {
  const id = useId();
  const stemGrad = `${id}-stem`;
  const loopGrad = `${id}-loop`;
  const ink = "var(--ink-1)";
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox={BRAND_VIEWBOX}
      role={title ? "img" : undefined}
      aria-hidden={title ? undefined : true}
      aria-label={title}
      className={className}
      {...svgProps}
    >
      {title && <title>{title}</title>}
      {!monochrome && (
        <defs>
          <linearGradient id={stemGrad} {...brandStemAxis}>
            <stop stopColor="var(--brand-start)" />
            <stop offset="1" stopColor="var(--brand-mid)" />
          </linearGradient>
          <linearGradient id={loopGrad} {...brandLoopAxis}>
            <stop stopColor="var(--brand-mid)" />
            <stop offset="0.68" stopColor="var(--brand-start)" />
            <stop offset="1" stopColor="var(--brand-end)" />
          </linearGradient>
        </defs>
      )}
      <path d={BRAND_P_STEM_PATH} fill={monochrome ? ink : `url(#${stemGrad})`} />
      <path d={BRAND_P_FACET_PATH} fill={monochrome ? ink : "var(--brand-start)"} fillOpacity={0.28} />
      <path d={BRAND_P_LOOP_PATH} fill={monochrome ? ink : `url(#${loopGrad})`} />
      <path d={BRAND_P_APEX_PATH} fill={monochrome ? ink : "var(--gold)"} />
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
