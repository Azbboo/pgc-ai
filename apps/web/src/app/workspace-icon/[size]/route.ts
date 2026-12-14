import { ImageResponse } from "next/og";
import { createElement } from "react";
import { paths } from "@/components/shared/brandPaths";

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
      width: Math.round(size * 0.68),
      height: Math.round((size * 0.68 * 30) / 38),
      viewBox: "0 0 38 30",
      xmlns: "http://www.w3.org/2000/svg",
      fill: "url(#track)",
    },
    createElement(
      "defs",
      null,
      createElement(
        "linearGradient",
        { id: "track", x1: "0%", y1: "80%", x2: "95%", y2: "20%" },
        createElement("stop", { stopColor: "#38bdf8" }),
        createElement("stop", { offset: ".55", stopColor: "#e2ecf8" }),
        createElement("stop", { offset: "1", stopColor: "#f59e0b" })
      )
    ),
    ...paths.map((d) => createElement("path", { d, key: d }))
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
          backgroundColor: "#090c12",
        },
      },
      mark
    ),
    { width: size, height: size }
  );
}
