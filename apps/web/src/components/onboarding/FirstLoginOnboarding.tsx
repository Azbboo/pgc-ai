"use client";

import { useEffect, useRef } from "react";
import { isOnboardingCompleted } from "@/lib/onboardingState";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { DeskSpotlightTour } from "./DeskSpotlightTour";
import { WorkbenchCalibrateModal } from "./WorkbenchCalibrateModal";

export function FirstLoginOnboarding({ ready }: { ready: boolean }) {
  const userId = useAuthStore((s) => s.authUser?.user_id);
  const generation = useAuthStore((s) => s.generation);
  const stage = useTerminalStore((s) => s.onboardingStage);
  const startOnboarding = useTerminalStore((s) => s.startOnboarding);
  const activeView = useTerminalStore((s) => s.activeView);
  const blocked = useTerminalStore((s) => Boolean(
    s.settingsModalOpen || s.guestAuthGate || s.shortcutsHelpOpen || s.commandPaletteOpen ||
    s.quickFillOpen || s.planDraft || s.notificationDrawerOpen || s.quickViewSymbol || s.drillModalOpen
  ));
  const seen = useRef<number | null>(null);
  const available = ready && activeView === "watch" && !blocked;

  useEffect(() => {
    if (!available || !userId || seen.current === generation) return;
    seen.current = generation;
    if (stage === "idle" && !isOnboardingCompleted(userId)) startOnboarding("calibrate");
  }, [available, userId, generation, stage, startOnboarding]);

  if (!available) return null;
  if (stage === "calibrate") return <WorkbenchCalibrateModal />;
  if (stage === "tour") return <DeskSpotlightTour />;
  return null;
}
