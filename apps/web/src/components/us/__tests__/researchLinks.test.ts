import { describe, expect, it } from "vitest";
import {
  beijing,
  beijingInstant,
  filingPage,
  filingRequest,
  researchLocation,
  stocks,
} from "../research/links";

describe("Cross-market research links", () => {
  it("round-trips both market identifiers without leaking notes", () => {
    const href = stocks("studies", "NVDA", "601138.SH", "0001045810-26-000088");
    expect(researchLocation(new URL(href, "https://example.org").searchParams)).toEqual({
      us: "NVDA",
      cn: "601138.SH",
      zone: "studies",
      filing: "0001045810-26-000088",
    });
    expect(researchLocation(new URLSearchParams("us=NVDA/opt&zone=unsafe&cn=601138&filing=2017"))).toEqual({
      us: "",
      cn: "",
      zone: "chart",
      filing: "",
    });
    expect(stocks("chart")).toBe("/us/stocks");
  });

  it("回看与接口使用同一个披露编号和北京时间，拒绝多余字符", () => {
    const at = "2026-11-17T21:20:51.000Z",
      id = "0001045810-26-000088";
    const path = filingPage("NVDA", at, id);
    const params = new URL(path, "https://example.org").searchParams;
    expect(beijingInstant(params.get("bj")!)).toBe(at);
    expect(researchLocation(params).filing).toBe(id);
    expect(filingRequest("NVDA", at, id)).toBe(
      "/us/earnings/NVDA?at=2026-11-17T21%3A20%3A51.000Z&accession=" + id
    );
    expect(beijingInstant("2026-11-18xT05:20:51")).toBe("");
  });

  it("keeps second precision for acceptance cutoffs with Eastern daylight time", () => {
    expect(beijing("2025-10-30T16:30:35-04:00")).toBe("2025-10-31 04:30:35");
    expect(beijing("2026-11-17T16:20:51-05:00")).toBe("2026-11-18 05:20:51");
    expect(beijingInstant("2026-11-18T05:20:50")).toBe("2026-11-17T21:20:50.000Z");
    expect(beijingInstant("2026-11-18T05:20")).toBe("2026-11-17T21:20:00.000Z");
    for (const input of ["2026-02-30T15:00", "invalid", "2026-12-18T24:01"])
      expect(beijingInstant(input)).toBe("");
    expect(beijing("2025-11-19T16:00:00")).toBe("");
  });
});
