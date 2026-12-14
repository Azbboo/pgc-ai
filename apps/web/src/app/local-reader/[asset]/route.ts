/** Build only the four static files used by the in-browser receipt reader. No user files reach this route. */
import { readFile } from "node:fs/promises";
import { join } from "node:path";

const files = new Map([
  ["reader.js", "tesseract.js/dist/worker.min.js"],
  ["core.wasm.js", "tesseract.js-core/tesseract-core-lstm.wasm.js"],
  ["chi_sim.traineddata.gz", "@tesseract.js-data/chi_sim/4.0.0_best_int/chi_sim.traineddata.gz"],
  ["eng.traineddata.gz", "@tesseract.js-data/eng/4.0.0_best_int/eng.traineddata.gz"],
]);

export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return Array.from(files.keys(), (asset) => ({ asset }));
}

export async function GET(_request: Request, ctx: { params: Promise<{ asset: string }> }) {
  const { asset } = await ctx.params;
  const path = files.get(asset);
  if (!path) return new Response(null, { status: 404 });
  const data = await readFile(join(process.cwd(), "node_modules", path));
  return new Response(new Uint8Array(data), {
    headers: {
      "Content-Type": asset.endsWith(".js")
        ? "application/javascript; charset=utf-8"
        : "application/octet-stream",
      "X-Content-Type-Options": "nosniff",
      "Cache-Control": "public, max-age=86400",
    },
  });
}
