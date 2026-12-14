import fs from "node:fs";
import path from "node:path";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { AnimatedMetricValue, RevealBlock, SpotlightCard } from "../AboutMotionPrimitives";

const preference = vi.hoisted(() => ({ value: null as boolean | null }));
vi.mock("motion/react", async (original) => ({
  ...(await original<typeof import("motion/react")>()),
  useReducedMotion: () => preference.value,
}));
import { evaluatePasswordStrength } from "@/components/auth/AuthHeroShowcase";
import { MOOD_PROFILES } from "@/components/about/EmotionMoodPlayground";
import { isAboutPath } from "@/lib/routes";

const WEB_SRC = path.resolve(__dirname, "../../..");

function readSrc(relPath: string): string {
  return fs.readFileSync(path.join(WEB_SRC, relPath), "utf-8");
}

function lineCount(relPath: string): number {
  return readSrc(relPath).split("\n").length;
}

describe("Auth redesign & standalone /about introduction page", () => {
  it("recognizes /about paths and evaluates password strength tiers accurately", () => {
    expect(isAboutPath("/about")).toBe(true);
    expect(isAboutPath("/about/section")).toBe(true);
    expect(isAboutPath("/")).toBe(false);
    expect(isAboutPath("/login")).toBe(false);

    expect(evaluatePasswordStrength("").score).toBe(0);
    expect(evaluatePasswordStrength("12345").score).toBe(1);
    expect(evaluatePasswordStrength("abc123").score).toBe(2);
    expect(evaluatePasswordStrength("Abc1234567").score).toBe(4);
  });

  it("removes hardcoded demo credentials and supports remember-username & /about links", () => {
    const authSplit = readSrc("components/auth/AuthSplitScreen.tsx");
    const authFields = readSrc("components/auth/AuthFormFields.tsx");
    const authHero = readSrc("components/auth/AuthHeroShowcase.tsx");
    const topBar = readSrc("components/layout/TopWorkstationBar.tsx");

    expect(authSplit).not.toContain("pgc2026");
    expect(authSplit).not.toContain("一键体验演示");
    expect(topBar).not.toContain("含一键演示");

    expect(authSplit).toContain("pgc_remembered_username");
    expect(authSplit).toContain('href="/about"');
    expect(authSplit).toContain("游客看盘");
    expect(authFields).toContain("记住用户名");
    expect(authHero).toContain("TerminalPreviewSlices");
    expect(authHero).toContain('href="/about"');
    expect(topBar).toContain('href="/about"');
    expect(topBar).toContain("了解产品");
    expect(topBar).toContain("产品介绍");
  });

  it("keeps all new/updated auth & /about files < 500 lines and free of prohibited jargon", () => {
    const files = [
      "app/about/page.tsx",
      "components/about/AboutLandingPage.tsx",
      "components/about/AboutMotionPrimitives.tsx",
      "components/about/EmotionMoodPlayground.tsx",
      "components/about/AboutBentoWidgets.tsx",
      "components/about/AboutSections.tsx",
      "components/showcase/TerminalPreviewSlices.tsx",
      "components/showcase/DefenseMicroTheater.tsx",
      "components/showcase/ShowcaseScenes.tsx",
      "components/onboarding/WorkbenchCalibrateModal.tsx",
      "components/onboarding/DeskSpotlightTour.tsx",
      "components/onboarding/FirstLoginOnboarding.tsx",
      "components/auth/AuthHeroShowcase.tsx",
      "components/auth/useUsernameAvailability.ts",
      "components/auth/AuthFormFields.tsx",
      "components/auth/AuthSplitScreen.tsx",
      "components/layout/TopWorkstationBar.tsx",
    ];

    const forbidden = [
      /\bDuckDB\b/i,
      /\bRedis\b/i,
      /\bJWT\b/i,
      /\bAPI\b/i,
      /\bJSON\b/i,
      /\bWebSocket\b/i,
      /\bPolygon\b/i,
      /\bMassive\b/i,
      /\bOPRA\b/i,
      /工程/,
      /\bVWAP\b/i,
      /\bVBP\b/i,
      /\bSOP\b/i,
      /\bRolling 20D\b/i,
      /\bLIVE\b/,
      /\bMeoZ\b/i,
      /AI 评级/,
      /AI 分级/,
      /AI待审/,
      /\b(?:IGNITE|BLEED|LAGGARD|Stage 3|SLOT|D3|Treemap)\b/,
    ];

    for (const rel of files) {
      expect(lineCount(rel), `${rel} should stay < 500 lines`).toBeLessThan(500);
      const raw = readSrc(rel);
      const withoutImports = raw
        .replace(/^import\s+[\s\S]*?from\s+["'][^"']+["'];?$/gm, "")
        .replace(/\/\*[\s\S]*?\*\//g, "")
        .replace(/(^|\s)\/\/.*$/gm, "");
      const jsxText = Array.from(withoutImports.matchAll(/>([^<>{}\n]+)</g)).map((m) => m[1]);
      const literals = Array.from(
        withoutImports.matchAll(/["'`]([^"'`\n]*(?:[\u4e00-\u9fff]| )[^"'`\n]*)["'`]/g)
      ).map((m) => m[1]);
      const userText = [...jsxText, ...literals].join("\n");

      for (const re of forbidden) {
        expect(re.test(userText), `${rel} matched forbidden term ${re}`).toBe(false);
      }
      expect(/\b(?:window\.)?(?:alert|confirm|prompt)\s*\(/.test(withoutImports)).toBe(false);
    }

    const sections = readSrc("components/about/AboutSections.tsx");
    expect(sections).toContain("08:45");
    expect(sections).toContain("09:25");
    expect(sections).toContain("15:25");
    expect(sections).toContain("不构成任何投资建议");
  });

  it("wires interactive emotion mood sandbox, reduced-motion accessibility, and auth focus safety", () => {
    expect(MOOD_PROFILES.map((m) => m.key)).toEqual([
      "ice",
      "start",
      "ferment",
      "climax",
      "ebb",
    ]);
    const ebb = MOOD_PROFILES.find((m) => m.key === "ebb");
    expect(ebb?.capPct).toBe(0);
    expect(ebb?.allowNewBuy).toBe(false);

    const aboutLanding = readSrc("components/about/AboutLandingPage.tsx");
    expect(aboutLanding).toContain('<MotionConfig reducedMotion="user">');
    expect(aboutLanding).toContain("ScrollProgressBeam");
    expect(aboutLanding).toContain("EmotionMoodPlayground");
    expect(aboutLanding).toContain("autoPlay");

    const authHero = readSrc("components/auth/AuthHeroShowcase.tsx");
    const authSplit = readSrc("components/auth/AuthSplitScreen.tsx");
    expect(authHero).toContain("autoPlay={!formFocused}");
    expect(authHero).toContain("opacity-80");
    expect(authHero).toContain("输入中 · 已暂停轮播");
    expect(authHero).toContain('<MotionConfig reducedMotion="user">');
    expect(authSplit).toContain("onFocusCapture");
    expect(authSplit).toContain("onBlurCapture");
    expect(authSplit).toContain("<AuthHeroColumn formFocused={formFocused}");
    expect(aboutLanding).toContain('["auction", "defense", "advisor", "hotmoney"]');
  });

  it("keeps the initial markup visible and identical for server, reduced and standard motion", () => {
    vi.stubGlobal("React", React);
    try {
      function render(reduced: boolean | null) {
        preference.value = reduced;
        const metric = React.createElement(AnimatedMetricValue, {
          target: 5600, suffix: "+", formatter: (n) => n.toLocaleString("en-US"),
        });
        const card = React.createElement(SpotlightCard, null, metric);
        return renderToStaticMarkup(React.createElement(RevealBlock, null, card));
      }
      const server = render(null);
      expect(server).toContain("5,600+");
      expect(server).toContain("motion-reduce:hidden");
      expect(server).not.toContain("opacity:0");
      expect(render(true)).toEqual(server);
      expect(render(false)).toEqual(server);
    } finally {
      preference.value = null;
      vi.unstubAllGlobals();
    }
  });
});
