// @vitest-environment jsdom

import { PracticeFeedback } from "@/modules/reports/components/PracticeFeedback";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(cleanup);

describe("专项反馈保留原完成标准和本次依据", () => {
  it("逐项显示达成情况，缺少判定时显示证据不足，并能查看回答", () => {
    const onEvidence = vi.fn();
    render(
      <PracticeFeedback
        target={{
          success_criteria: ["定位来源", "验证失效边界", "设计回归样本"],
        }}
        assessments={[
          {
            criterion: "定位来源",
            status: "met",
            turn_id: "answer-1",
            revision: 2,
            quote: "先核对检索结果中的制度版本",
          },
          {
            criterion: "验证失效边界",
            status: "not_met",
            turn_id: "answer-2",
            revision: 1,
            quote: "只验证了一条正常查询",
          },
        ]}
        onEvidence={onEvidence}
      />,
    );
    const rows = screen.getAllByRole("listitem");
    expect(within(rows[0]).getByText("已达成")).toBeDefined();
    expect(
      within(rows[0]).getByText("先核对检索结果中的制度版本"),
    ).toBeDefined();
    expect(within(rows[1]).getByText("仍需练习")).toBeDefined();
    expect(within(rows[2]).getByText("证据不足")).toBeDefined();
    expect(within(rows[2]).queryByRole("button")).toBeNull();
    fireEvent.click(
      screen.getByRole("button", { name: "查看「定位来源」对应回答" }),
    );
    expect(onEvidence).toHaveBeenCalledWith("answer-1");
  });

  it("不把下一次练习的标准混入本次判定", () => {
    render(
      <PracticeFeedback
        target={{ success_criteria: ["本次目标"] }}
        assessments={[
          {
            criterion: "其他目标",
            status: "met",
            turn_id: "answer-3",
            revision: 1,
            quote: "这句原话不对应本次标准",
          },
        ]}
        onEvidence={vi.fn()}
      />,
    );
    expect(screen.getByText("本次目标")).toBeDefined();
    expect(screen.getByText("证据不足")).toBeDefined();
    expect(screen.queryByText("其他目标")).toBeNull();
    expect(screen.queryByText("已达成")).toBeNull();
  });

  it("历史报告没有保存完成标准时说明缺失", () => {
    render(
      <PracticeFeedback target={null} assessments={[]} onEvidence={vi.fn()} />,
    );
    expect(screen.getByText(/没有保存逐项完成标准/)).toBeDefined();
    expect(screen.queryByRole("list")).toBeNull();
  });
});
