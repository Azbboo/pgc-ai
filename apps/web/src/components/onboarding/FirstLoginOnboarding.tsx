"use client";

import { useEffect, useRef, useState } from "react";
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
  const [calibrateMounted, setCalibrateMounted] = useState(false);

  useEffect(() => {
    if (!available || !userId || seen.current === generation) return;
    seen.current = generation;
    if (stage === "idle" && !isOnboardingCompleted(userId)) startOnboarding("calibrate");
  }, [available, userId, generation, stage, startOnboarding]);

  useEffect(() => {
    if (!available) {
      setCalibrateMounted(false);
    } else if (stage === "calibrate") {
      setCalibrateMounted(true);
    }
  }, [available, stage]);

  if (!available) return null;
  return (
    <>
      {(stage === "calibrate" || calibrateMounted) && (
        <WorkbenchCalibrateModal open={stage === "calibrate"} />
      )}
      {stage === "tour" && <DeskSpotlightTour />}
    </>
  );
}
