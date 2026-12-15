/** The parent establishes the positioning context. Never displace its toolbar or rows. */
export function FetchingBar({ active }: { active: boolean }) {
  if (!active) return null;
  return (
    <div
      role="progressbar"
      aria-label="正在更新"
      data-fetching-bar=""
      className="pointer-events-none absolute inset-x-0 top-0 z-30 !m-0 h-[1.5px] overflow-hidden bg-optic/20"
    >
      <div className="h-full w-1/3 bg-optic/75 motion-safe:animate-[pgc-boot-beam_1.2s_ease-in-out_infinite] motion-reduce:w-full" />
    </div>
  );
}
