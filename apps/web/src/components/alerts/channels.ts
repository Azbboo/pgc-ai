import { notifyHiddenWindow } from "./notificationWindow";

/** Browser channels stay silent unless explicitly enabled. No price, symbol or account on the lock screen. */
export function signalAlert(flags: { desktop?: boolean; sound?: boolean; event_id?: string }) {
  if (flags.desktop) {
    try {
      notifyHiddenWindow(flags.event_id);
    } catch {
      /* Device policy can disable notifications. The in-app reminder stays available. */
    }
  }
  if (!flags.sound || !("AudioContext" in window)) return;
  try {
    const audio = new AudioContext();
    if (audio.state !== "running") {
      void audio.close();
      return;
    }
    const source = audio.createOscillator();
    const gain = audio.createGain();
    source.frequency.value = 660;
    gain.gain.value = 0.035;
    gain.gain.exponentialRampToValueAtTime(0.00001, audio.currentTime + 0.24);
    source.connect(gain).connect(audio.destination);
    source.onended = () => {
      source.disconnect();
      gain.disconnect();
      void audio.close();
    };
    source.start();
    source.stop(audio.currentTime + 0.25);
  } catch {
    /* The in-app record remains available. */
  }
}
