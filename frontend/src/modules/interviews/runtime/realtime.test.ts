import { StableTranscripts } from "@/modules/interviews/runtime/realtime";
import { describe, expect, it } from "vitest";

describe("实时转写按提交顺序稳定合并", () => {
  it("乱序 final 和重复事件不覆盖已确定文本，也不会抢先成为稳定答案", () => {
    const transcript = new StableTranscripts();
    expect(
      transcript.apply({
        seq: 1,
        type: "final",
        item_id: "b",
        text: "验证边界。",
      })?.stable,
    ).toBe(false);
    transcript.apply({
      seq: 2,
      type: "committed",
      item_id: "a",
      previous_item_id: null,
    });
    transcript.apply({
      seq: 3,
      type: "committed",
      item_id: "b",
      previous_item_id: "a",
    });
    expect(
      transcript.apply({
        seq: 4,
        type: "final",
        item_id: "a",
        text: "先复现，",
      }),
    ).toEqual({ text: "先复现，验证边界。", stable: true });
    expect(
      transcript.apply({
        seq: 4,
        type: "delta",
        item_id: "a",
        delta: "错误重复",
      }),
    ).toBeNull();
    expect(
      transcript.apply({
        seq: 5,
        type: "final",
        item_id: "a",
        text: "覆盖旧文本",
      })?.text,
    ).toBe("先复现，验证边界。");
  });
});
