import { describe, expect, it, vi } from "vitest";
import { readDiagnosis } from "../copilotStream";

function stream(content: string, chunkSize = 4) {
  const data = new TextEncoder().encode(content);
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (let i = 0; i < data.length; i += chunkSize) {
        controller.enqueue(data.slice(i, i + chunkSize));
      }
      controller.close();
    },
  });
}

describe("Reading diagnosis updates", () => {
  it("assembles Chinese text and source metadata across arbitrary byte boundaries", async () => {
    const onUpdate = vi.fn();
    const response = stream(
      [
        ": connected",
        'data: {"delta":"成交"}',
        'data: {"delta":"量"}',
        'data: {"meta":{"engine_mode":"量化规则视图"}}',
        "data: [DONE]",
      ].join("\r\n\r\n"),
      1
    );
    await readDiagnosis(response, onUpdate);
    expect(onUpdate.mock.calls).toEqual([
      ["成交", undefined],
      ["成交量", undefined],
      ["成交量", "量化规则视图"],
    ]);
    expect(response.locked).toBe(false);
  });

  it("replaces partial text completely and attributes only the finished answer", async () => {
    const update = vi.fn();
    await readDiagnosis(
      stream(
        [
          'data: {"delta":"残片"}',
          'data: {"replace":"日线范围"}',
          'data: {"delta":"核对完毕"}',
          'data: {"meta":{"engine_mode":"量化规则视图"}}',
          "data: [DONE]",
        ].join("\n\n")
      ),
      update
    );
    expect(update.mock.calls.at(-1)).toEqual(["日线范围核对完毕", "量化规则视图"]);
    expect(update.mock.calls.slice(0, -1).every(([, source]) => source === undefined)).toBe(true);
  });

  it.each([
    'data: {"delta":"未完成"}\n',
    "data: [DONE]\n",
    "data: not-valid\n",
    'data: {"delta":"中断"}\ndata: {"error":"failed"}\ndata: [DONE]\n',
  ])("rejects incomplete replies and releases the reader", async (body) => {
    const response = stream(body);
    await expect(readDiagnosis(response, vi.fn())).rejects.toThrow();
    expect(response.locked).toBe(false);
  });
});
