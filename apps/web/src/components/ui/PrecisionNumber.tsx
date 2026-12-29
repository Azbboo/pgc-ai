"use client";

import { useEffect, useRef, useState } from "react";
import type { Format, NumberFlowElement, NumberFlowProps } from "@number-flow/react";
import { amount } from "@/components/trade/journal";
import { fmtPct, fmtPrice, safeNum } from "@/lib/formatters";
import { NUMBER_FLOW_TIMINGS } from "@/lib/motionPresets";
import { useMotionGuard } from "@/lib/useMotionGuard";

export type PrecisionNumberMode = "price" | "pct" | "amount" | "integer";

export interface PrecisionNumberProps {
  value: number | null | undefined;
  mode?: PrecisionNumberMode;
  digits?: number;
  showPlus?: boolean;
  useGrouping?: boolean;
  prefix?: string;
  suffix?: string;
  emptyText?: string;
  masked?: boolean;
  maskText?: string;
  /** Changing this key resets the NumberFlow host cleanly so it never rolls across contexts. */
  contextKey?: string;
  formatter?: (n: number) => string;
  className?: string;
}

export interface PrecisionNumberPlan {
  kind: "masked" | "static" | "flow";
  text: string;
  canFlow: boolean;
  nfValue: number;
  locales: string;
  format: Format;
  prefix: string;
  suffix: string;
}

type NumberFlowComponent = React.ForwardRefExoticComponent<
  NumberFlowProps & React.RefAttributes<NumberFlowElement>
>;

let cachedNumberFlow: NumberFlowComponent | null = null;
let numberFlowPromise: Promise<NumberFlowComponent | null> | null = null;

function loadNumberFlow(): Promise<NumberFlowComponent | null> {
  if (cachedNumberFlow) return Promise.resolve(cachedNumberFlow);
  if (!numberFlowPromise) {
    numberFlowPromise = import("@number-flow/react")
      .then((mod) => {
        cachedNumberFlow = mod.default;
        return cachedNumberFlow;
      })
      .catch(() => null);
  }
  return numberFlowPromise;
}

const intlCache = new Map<string, Intl.NumberFormat>();

function getIntlFormatter(locales: string, format: Format): Intl.NumberFormat {
  const key = `${locales}:${JSON.stringify(format)}`;
  let fmt = intlCache.get(key);
  if (!fmt) {
    fmt = new Intl.NumberFormat(locales, format);
    intlCache.set(key, fmt);
  }
  return fmt;
}

export function browserSupportsNumberFlow(): boolean {
  if (typeof window === "undefined") return false;
  return (
    typeof customElements !== "undefined" &&
    typeof HTMLElement !== "undefined" &&
    typeof HTMLElement.prototype.attachShadow === "function" &&
    typeof window.matchMedia === "function" &&
    typeof Element !== "undefined" &&
    typeof Element.prototype.animate === "function"
  );
}

/**
 * Pure formatting & exact-equivalence resolver.
 * Repository formatters (`fmtPrice`, `fmtPct`, `amount`) remain the single source of truth:
 * if Intl.NumberFormat / NumberFlow diverges on any edge value (e.g. 1.005 or 2.675),
 * it falls back to exact static text.
 */
export function resolvePrecisionNumberPlan({
  value,
  mode = "price",
  digits,
  showPlus = true,
  useGrouping,
  prefix = "",
  suffix = "",
  emptyText,
  masked = false,
  maskText = "••••",
  formatter,
}: Omit<PrecisionNumberProps, "contextKey" | "className">): PrecisionNumberPlan {
  if (masked) {
    return {
      kind: "masked",
      text: maskText,
      canFlow: false,
      nfValue: 0,
      locales: "en-US",
      format: {},
      prefix: "",
      suffix: "",
    };
  }

  const effectiveDigits = digits ?? (mode === "integer" ? 0 : 2);
  const raw = safeNum(value, Number.NaN);

  if (!Number.isFinite(raw)) {
    const fallback = emptyText ?? (mode === "amount" ? "—" : "--");
    return {
      kind: "static",
      text: fallback,
      canFlow: false,
      nfValue: 0,
      locales: "en-US",
      format: {},
      prefix: "",
      suffix: "",
    };
  }

  let canonicalText: string;
  let nfValue: number;
  let locales: string;
  let grouping: boolean;
  let resolvedPrefix = prefix;
  let resolvedSuffix = suffix;

  if (mode === "pct") {
    canonicalText = `${prefix}${fmtPct(raw, effectiveDigits, showPlus)}${suffix}`;
    // Normalize only true +/-0 while preserving +0.00% / -0.00% for tiny signed values like +/-0.001.
    nfValue = raw === 0 ? 0 : raw;
    locales = "en-US";
    grouping = false;
    resolvedPrefix = `${prefix}${showPlus && raw > 0 ? "+" : ""}`;
    resolvedSuffix = `%${suffix}`;
  } else if (mode === "amount") {
    canonicalText = `${prefix}${amount(raw, false, effectiveDigits)}${suffix}`;
    nfValue = Math.abs(raw) < 0.5 * 10 ** -effectiveDigits ? 0 : raw;
    locales = "zh-CN";
    grouping = true;
  } else if (mode === "integer") {
    const rounded = Math.round(raw);
    const normalized = rounded === 0 ? 0 : rounded;
    grouping = useGrouping ?? false;
    locales = "en-US";
    const formatted = formatter
      ? formatter(normalized)
      : grouping
        ? normalized.toLocaleString("en-US", { maximumFractionDigits: 0 })
        : String(normalized);
    canonicalText = `${prefix}${formatted}${suffix}`;
    nfValue = normalized;
  } else {
    // "price"
    canonicalText = `${prefix}${fmtPrice(raw, effectiveDigits)}${suffix}`;
    nfValue = raw === 0 ? 0 : raw;
    locales = "en-US";
    grouping = false;
  }

  const format: Format = {
    minimumFractionDigits: effectiveDigits,
    maximumFractionDigits: effectiveDigits,
    useGrouping: grouping,
  };

  let nfRendered = "";
  try {
    nfRendered = `${resolvedPrefix}${getIntlFormatter(locales, format).format(nfValue)}${resolvedSuffix}`;
  } catch {
    nfRendered = "";
  }

  if (nfRendered !== canonicalText) {
    return {
      kind: "static",
      text: canonicalText,
      canFlow: false,
      nfValue,
      locales,
      format,
      prefix: resolvedPrefix,
      suffix: resolvedSuffix,
    };
  }

  return {
    kind: "flow",
    text: canonicalText,
    canFlow: true,
    nfValue,
    locales,
    format,
    prefix: resolvedPrefix,
    suffix: resolvedSuffix,
  };
}

export function PrecisionNumber({
  value,
  mode = "price",
  digits,
  showPlus = true,
  useGrouping,
  prefix = "",
  suffix = "",
  emptyText,
  masked = false,
  maskText = "••••",
  contextKey,
  formatter,
  className,
}: PrecisionNumberProps) {
  const { hydrated, motionPaused } = useMotionGuard();
  const [FlowComp, setFlowComp] = useState<NumberFlowComponent | null>(() => cachedNumberFlow);
  const flowRef = useRef<NumberFlowElement | null>(null);
  const loadGenRef = useRef(0);

  const plan = resolvePrecisionNumberPlan({
    value,
    mode,
    digits,
    showPlus,
    useGrouping,
    prefix,
    suffix,
    emptyText,
    masked,
    maskText,
    formatter,
  });

  // Load `@number-flow/react` lazily on the client; cancel stale promises across mask/motionPaused/context/unmount transitions.
  useEffect(() => {
    const gen = ++loadGenRef.current;
    if (!hydrated || masked || motionPaused || !plan.canFlow || !browserSupportsNumberFlow()) {
      return () => {
        loadGenRef.current += 1;
      };
    }
    if (cachedNumberFlow) {
      setFlowComp(() => cachedNumberFlow);
      return () => {
        loadGenRef.current += 1;
      };
    }
    void loadNumberFlow().then((loaded) => {
      if (loadGenRef.current !== gen || !loaded) return;
      setFlowComp(() => loaded);
    });
    return () => {
      loadGenRef.current += 1;
    };
  }, [hydrated, masked, motionPaused, plan.canFlow, contextKey]);

  // Immediately settle any active WAAPI animations inside Shadow DOM when reduced-motion or theme-switch activates.
  useEffect(() => {
    if (!motionPaused) return;
    const el = flowRef.current;
    const animations = el?.shadowRoot?.getAnimations?.();
    if (!animations?.length) return;
    for (const anim of animations) {
      try {
        anim.finish();
      } catch {
        anim.cancel();
      }
    }
  }, [motionPaused]);

  // Mask-first invariant: return static mask text directly and unmount any `<number-flow-react>` host.
  if (plan.kind === "masked") {
    return <>{plan.text}</>;
  }

  // SSR, first client frame, reduced-motion, theme-switching, unsupported browser, or non-exact rounding edge -> exact static text.
  if (!hydrated || motionPaused || !plan.canFlow || !FlowComp || !browserSupportsNumberFlow()) {
    return <>{plan.text}</>;
  }

  return (
    <FlowComp
      key={contextKey ?? "default"}
      ref={flowRef}
      value={plan.nfValue}
      locales={plan.locales}
      format={plan.format}
      prefix={plan.prefix || undefined}
      suffix={plan.suffix || undefined}
      transformTiming={NUMBER_FLOW_TIMINGS.transformTiming}
      spinTiming={NUMBER_FLOW_TIMINGS.spinTiming}
      opacityTiming={NUMBER_FLOW_TIMINGS.opacityTiming}
      respectMotionPreference
      animated={!motionPaused}
      className={className}
    />
  );
}
