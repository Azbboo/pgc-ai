import type { SVGProps } from "react";

export interface PgcBrandMarkProps extends Omit<SVGProps<SVGSVGElement>, "width" | "height"> {
  /** Icon width & height in pixels (default: 24) */
  size?: number;
  /** Render in pure monochrome using --ink-1 (default: false, uses --ink-1 + A-share crimson --up) */
  monochrome?: boolean;
  /** Accessible title when mark stands alone without visible brand text */
  title?: string;
}

/**
 * PGC · Perpetual Growth Capital（永赚资本）官方矢量标志
 * 1A 复利倍增无限：24° 黄金仰角 × 小环生大环（1:1.36）× 实心精雕箭簇（长红点睛）
 * 自动适配午夜黑（#F1F5F9 / #F23645）与日光浅（#0F172A / #E11D48）双主题令牌。
 */
export function PgcBrandMark({
  size = 24,
  monochrome = false,
  title,
  className,
  ...svgProps
}: PgcBrandMarkProps) {
  const accentColor = monochrome ? "var(--ink-1)" : "var(--up)";

  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      role={title ? "img" : undefined}
      aria-hidden={title ? undefined : true}
      aria-label={title}
      className={className}
      {...svgProps}
    >
      {title ? <title>{title}</title> : null}
      {/* 左小环本金底盘与中枢左侧回流段 */}
      <path
        d="M8.2 23.2A3.6 3.6 0 1 1 8.89 16.07L10.82 16.45"
        stroke="var(--ink-1)"
        strokeWidth="2.9"
        strokeLinecap="butt"
      />
      {/* 右大环稳健承接与中枢右侧回流段 */}
      <path
        d="M17.1 17.67L20.86 18.41A4.9 4.9 0 0 0 26.65 12.92"
        stroke="var(--ink-1)"
        strokeWidth="2.9"
        strokeLinecap="butt"
      />
      {/* 复利主升长红丝带：由左环底腹跃起穿过中枢，沿右大环切线破环而出 */}
      <path
        d="M8.2 23.2A3.6 3.6 0 0 0 11.28 21.47L17.61 11.05A4.9 4.9 0 0 1 19.5 9.27L24.4 6.67"
        stroke={accentColor}
        strokeWidth="2.9"
        strokeLinecap="round"
      />
      {/* 实心精雕突破箭簇 */}
      <path d="M27.36 5.1L21.09 5.43L23.85 6.96L23.57 10.11L27.36 5.1Z" fill={accentColor} />
    </svg>
  );
}

export interface PgcBrandBadgeProps {
  /** Compact sizes matching TopWorkstationBar (sm), mobile auth (md), and desktop auth (lg) */
  size?: "sm" | "md" | "lg";
  className?: string;
}

const BADGE_SIZE_MAP = {
  sm: { box: "h-6 w-6 rounded", icon: 18 },
  md: { box: "h-7 w-7 rounded-md", icon: 21 },
  lg: { box: "h-8 w-8 rounded-lg", icon: 24 },
} as const;

export function PgcBrandBadge({ size = "sm", className = "" }: PgcBrandBadgeProps) {
  const { box, icon } = BADGE_SIZE_MAP[size];

  return (
    <span
      className={`inline-flex shrink-0 items-center justify-center border border-hairline bg-subtle/90 shadow-sm ${box} ${className}`.trim()}
    >
      <PgcBrandMark size={icon} />
    </span>
  );
}
