import { ImageResponse } from "next/og";
import { createElement } from "react";
import {
  BRAND_P_APEX_PATH, BRAND_P_STEM_PATH, BRAND_P_FACET_PATH, BRAND_P_LOOP_PATH,
  BRAND_VIEWBOX, brandStemAxis, brandLoopAxis,
} from "@/components/shared/brandPaths";

export const dynamic = "force-static";
export function generateStaticParams() {
  return ["180", "192", "512"].map((size) => ({ size }));
}

export async function GET(_request: Request, { params }: { params: Promise<{ size: string }> }) {
  const size = Number((await params).size);
  if (![180, 192, 512].includes(size)) return new Response(null, { status: 404 });
  const mark = createElement(
    "svg",
    {
      width: Math.round(size * 0.8),
      height: Math.round(size * 0.8),
      viewBox: BRAND_VIEWBOX,
      xmlns: "http://www.w3.org/2000/svg",
    },
    createElement(
      "defs",
      null,
      createElement(
        "linearGradient",
        { id: "stem", ...brandStemAxis },
        createElement("stop", { stopColor: "#38bdf8" }),
        createElement("stop", { offset: "1", stopColor: "#eef2f8" })
      ),
      createElement(
        "linearGradient",
        { id: "loop", ...brandLoopAxis },
        createElement("stop", { stopColor: "#eef2f8" }),
        createElement("stop", { offset: "0.68", stopColor: "#38bdf8" }),
        createElement("stop", { offset: "1", stopColor: "#f59e0b" })
      )
    ),
    createElement("path", { d: BRAND_P_STEM_PATH, fill: "url(#stem)" }),
    createElement("path", { d: BRAND_P_FACET_PATH, fill: "#38bdf8", fillOpacity: 0.28 }),
    createElement("path", { d: BRAND_P_LOOP_PATH, fill: "url(#loop)" }),
    createElement("path", { d: BRAND_P_APEX_PATH, fill: "#f59e0b" })
  );
  return new ImageResponse(
    createElement(
      "div",
      {
        style: {
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          width: "100%",
          height: "100%",
          backgroundColor: "#08090c",
          backgroundImage: "linear-gradient(145deg, #101726 0%, #090c12 58%, #15110b 100%)",
          boxShadow: `inset 0 0 0 ${Math.max(1, Math.round(size / 160))}px #243044`,
        },
      },
      mark
    ),
    { width: size, height: size }
  );
}
