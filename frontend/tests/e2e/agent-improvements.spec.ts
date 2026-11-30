import { expect, test, type Page } from "@playwright/test";

const positionName = "AI Agent 开发实习生（企业知识库与任务自动化方向）";
const jobDescription =
  "岗位职责\n开发企业知识库与工具调用工作流。\n任职要求\n具备 MCP 工具接入实践。\n加分项\nPDF 与 OCR 解析经验优先。";
const answer = {
  id: "practice-answer",
  role: "candidate",
  kind: "answer",
  topic_id: "practice_1",
  content: "我核对了制度版本，但只验证了一条正常查询。",
  revision: 2,
  input_mode: "text",
};

async function fixtureApi(page: Page, responses: Record<string, unknown> = {}) {
  const fixtures: Record<string, unknown> = {
    "/me": {
      id: "browser-fixture",
      nickname: "测试同学",
      role: "admin",
      recruitment_stage: "internship",
      settings: {
        default_type: "professional",
        default_duration: 30,
        default_difficulty: "junior",
        default_persona: "standard",
        default_answer_mode: "text",
      },
    },
    "/model-assignments": { assignments: {}, resolved: {} },
    "/resumes": { items: [] },
    "/speech-settings": { asr: "disabled", tts: "disabled" },
    "/positions": {
      items: [
        {
          id: "agent-intern",
          category: "Agent",
          name: positionName,
          description: "企业知识库与任务自动化",
          skills: ["RAG", "Python"],
          default_jd: jobDescription,
          enabled: true,
          builtin: true,
        },
      ],
    },
    ...responses,
  };
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname.replace("/api/v1", "");
    if (!(path in fixtures)) throw new Error(`未提供测试响应：${path}`);
    await route.fulfill({ json: fixtures[path] });
  });
}

test("按 JD 搜到 Agent 实习岗并查看完整要求", async ({ page }, testInfo) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await fixtureApi(page);
  await page.goto("/interviews/new?step=1");
  await page.getByLabel("搜索岗位").fill("MCP");
  await page
    .getByRole("button", {
      name: new RegExp(positionName.replace(/[（）]/g, ".")),
    })
    .click();
  await expect(page.getByText("完整岗位 JD", { exact: true })).toBeVisible();
  await expect(page.getByText(/PDF 与 OCR 解析经验优先/)).toBeVisible();
  await page.getByLabel("搜索岗位").fill("OCR");
  await expect(
    page.getByRole("button", { name: /AI Agent 开发实习生/ }),
  ).toBeVisible();
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(width);
  }
  await page.screenshot({
    path: testInfo.outputPath("agent-job-mobile.png"),
    fullPage: true,
  });
  expect(errors).toEqual([]);
});

test("专项反馈显示原标准和证据，支持定位回答", async ({ page }, testInfo) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await fixtureApi(page, {
    "/interviews/practice-fixture": {
      id: "practice-fixture",
      position_name: positionName,
      type: "professional",
      created_at: "2026-11-19T10:00:00Z",
      elapsed_ms: 120000,
    },
    "/interviews/practice-fixture/transcript": { items: [answer] },
    "/interviews/practice-fixture/report": {
      id: "report-fixture",
      session_kind: "focused_practice",
      status: "ready",
      report_scope: "partial",
      practice_outcome: "needs_practice",
      practice_target: {
        success_criteria: ["定位制度版本", "验证异常查询", "检验任务完成"],
      },
      summary: "本次已定位引用来源，验证范围仍需补充。",
      end_reason: "practice_completed",
      coverage: {
        practice_assessments: [
          {
            criterion: "定位制度版本",
            status: "met",
            turn_id: answer.id,
            revision: 2,
            quote: "我核对了制度版本",
          },
          {
            criterion: "验证异常查询",
            status: "not_met",
            turn_id: answer.id,
            revision: 2,
            quote: "只验证了一条正常查询",
          },
          {
            criterion: "检验任务完成",
            status: "unknown",
            turn_id: null,
            revision: null,
            quote: "",
          },
        ],
      },
      dimensions: [],
      strengths: [],
      improvements: [],
      question_reviews: [
        {
          topic_id: "practice_1",
          title: "知识库回答核验",
          question: "你如何验证这个知识库回答？",
          score: null,
          answers: [answer],
          highlights: [],
          issues: [],
          key_points: [],
        },
      ],
      next_steps: [],
      rubric_version: "rubric_v2",
      assessment_plan_version: "focused_v1",
      evaluator_version: "browser-fixture",
      revision: 1,
    },
  });
  await page.goto("/interviews/practice-fixture/report");
  const criteria = page.getByRole("region", { name: "本次完成标准" });
  await expect(criteria.getByText("已达成", { exact: true })).toBeVisible();
  await expect(criteria.getByText("仍需练习", { exact: true })).toBeVisible();
  await expect(criteria.getByText("证据不足", { exact: true })).toBeVisible();
  await expect(
    criteria.getByText("我核对了制度版本", { exact: true }),
  ).toBeVisible();
  await criteria
    .getByRole("button", { name: "查看「定位制度版本」对应回答" })
    .click();
  await expect(page).toHaveURL(/#answer-practice-answer$/);
  await expect(page.locator("#answer-practice-answer")).toBeInViewport();
  await page.locator("#overview").scrollIntoViewIfNeeded();
  await page.screenshot({
    path: testInfo.outputPath("practice-feedback-desktop.png"),
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await page.screenshot({
    path: testInfo.outputPath("practice-feedback-mobile.png"),
    fullPage: true,
  });
  expect(errors).toEqual([]);
});
