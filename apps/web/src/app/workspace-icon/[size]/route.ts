import { ImageResponse } from "next/og";
import { createElement } from "react";
import { BRAND_APEX_PATH, BRAND_RETICLE_PATH, BRAND_STEP_PATH, BRAND_VIEWBOX, brandAxis } from "@/components/shared/brandPaths";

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
      fill: "url(#track)",
    },
    createElement(
      "defs",
      null,
      createElement(
        "linearGradient",
        { id: "track", ...brandAxis },
        createElement("stop", { stopColor: "#38bdf8" }),
        createElement("stop", { offset: ".55", stopColor: "#eef2f8" }),
        createElement("stop", { offset: "1", stopColor: "#f59e0b" })
      )
    ),
    createElement("path", { d: BRAND_RETICLE_PATH, fill: "#64748B" }),
    createElement("path", { d: BRAND_STEP_PATH }),
    createElement("path", { d: BRAND_APEX_PATH })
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
        },
      },
      mark
    ),
    { width: size, height: size }
  );
}
