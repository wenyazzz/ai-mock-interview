import { expect, test, type Page } from "@playwright/test";

const answer =
  "我先明确目标和约束，再比较可选方案。我负责需求拆解和实现，使用对照实验验证结果，并保留测试记录。选择当前方案是因为实现成本更低，但在更大规模下需要调整；我会先复现故障、定位边界，再验证改进。";
const password = process.env.E2E_PASSWORD || "Interview2026!";

async function signIn(page: Page) {
  await page.goto("/login");
  await page
    .getByLabel("用户名", { exact: true })
    .fill(process.env.E2E_USERNAME || "e2e_admin");
  await page.getByLabel("密码", { exact: true }).fill(password);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page).toHaveURL(/\/dashboard/);
}

test("真实文字面试、报告与提早退出", async ({ page }) => {
  test.setTimeout(120_000);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  await signIn(page);
  // Browser voice services are independently configurable; this test exercises text.
  await page.request.put("/api/v1/speech-settings", {
    data: {
      asr: "disabled",
      tts: "disabled",
      asr_config_id: null,
      tts_config_id: null,
      asr_model: "whisper-1",
      tts_model: "tts-1",
      tts_voice: "alloy",
    },
  });
  await page.goto("/interviews/new?step=1");
  await page.getByRole("button", { name: /后端开发工程师/ }).click();
  await page.getByRole("button", { name: "下一步", exact: true }).click();
  await expect(page).toHaveURL(/step=2/);
  await page.getByRole("button", { name: /不使用简历/ }).click();
  await page.getByRole("button", { name: "下一步", exact: true }).click();
  await expect(page).toHaveURL(/step=3/);
  await page.getByRole("button", { name: "15 分钟", exact: true }).click();
  await page.getByRole("button", { name: "文字", exact: true }).click();
  await page.getByRole("button", { name: "下一步", exact: true }).click();
  await expect(page).toHaveURL(/step=4/);
  await page
    .getByRole("button", { name: /进入面试准备|创建面试|开始面试/ })
    .click();
  await expect(page).toHaveURL(/\/room\//);
  const interviewId = page.url().split("/room/")[1].split("?")[0];
  await expect(page.getByRole("button", { name: "只用文字作答" })).toBeEnabled({
    timeout: 20_000,
  });
  await page.screenshot({
    path: "test-results/visual/room-preparation.png",
    fullPage: true,
  });
  await page.getByRole("button", { name: "只用文字作答" }).click();
  await expect(page.getByLabel("我的回答", { exact: true })).toBeEnabled();
  await page
    .getByLabel("我的回答", { exact: true })
    .fill(
      "我是计算机专业应届生，做过课程项目。我希望练习后端岗位的基础知识、个人贡献和方案推理。",
    );
  await page.getByRole("button", { name: "提交回答", exact: true }).click();
  await expect(page.getByLabel("我的回答", { exact: true })).toBeEnabled();
  await page.screenshot({
    path: "test-results/visual/interview-room.png",
    fullPage: true,
  });
  let priorQuestion = "";
  for (let round = 0; round < 14; round++) {
    const ended = await page
      .getByRole("heading", { name: "本场面试已结束" })
      .isVisible()
      .catch(() => false);
    if (ended) break;
    const noQuestions = page.getByRole("button", {
      name: "没有问题，结束本场",
    });
    if (await noQuestions.isVisible().catch(() => false)) {
      try {
        await noQuestions.click({ timeout: 5000 });
      } catch (error) {
        const ended = page.getByRole("heading", { name: "本场面试已结束" });
        if (!(await ended.isVisible())) throw error;
        await expect(ended).toBeVisible();
      }
      break;
    }
    await expect(page.getByLabel("我的回答", { exact: true })).toBeEnabled({
      timeout: 20_000,
    });
    const currentQuestion = await page.locator("h1.question").innerText();
    expect(currentQuestion).not.toBe(priorQuestion);
    priorQuestion = currentQuestion;
    await page.getByLabel("我的回答", { exact: true }).fill(answer);
    try {
      await page
        .getByRole("button", { name: "提交回答", exact: true })
        .click({ timeout: 5000 });
    } catch (error) {
      // The final reply may finish the session between reading the question
      // and clicking. Only that verified terminal state ends this loop.
      const ended = page.getByRole("heading", { name: "本场面试已结束" });
      if (!(await ended.isVisible())) throw error;
      await expect(ended).toBeVisible();
      break;
    }
    await expect(
      page.getByRole("button", { name: "提交回答", exact: true }),
    ).toBeDisabled();
    await expect
      .poll(async () => {
        if (
          await page
            .getByRole("heading", { name: "本场面试已结束" })
            .isVisible()
            .catch(() => false)
        )
          return true;
        return (
          (await page
            .locator("h1.question")
            .innerText()
            .catch(() => "")) !== currentQuestion
        );
      })
      .toBe(true);
  }
  await expect(
    page.getByRole("heading", { name: "本场面试已结束" }),
  ).toBeVisible({ timeout: 20_000 });
  await page.getByRole("link", { name: "查看评估报告" }).click();
  await expect(page.getByText("完整报告", { exact: true })).toBeVisible({
    timeout: 20_000,
  });
  await expect(page.getByText("核心点证据覆盖", { exact: true })).toBeVisible();
  await page.screenshot({
    path: "test-results/visual/report-full.png",
    fullPage: true,
  });
  await page.getByRole("button", { name: "查看完整对话", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(
    page.getByRole("dialog").getByText(answer, { exact: true }).first(),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).not.toBeVisible();
  const reportBefore = await (
    await page.request.get(`/api/v1/interviews/${interviewId}/report`)
  ).json();
  await page.reload();
  await expect(page.getByText("完整报告", { exact: true })).toBeVisible();
  const reportAfter = await (
    await page.request.get(`/api/v1/interviews/${interviewId}/report`)
  ).json();
  expect(reportAfter.id).toBe(reportBefore.id);
  expect(reportAfter.revision).toBe(reportBefore.revision);
  expect(reportAfter.overall_score).toBeGreaterThanOrEqual(0);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({
    path: "test-results/visual/report-mobile.png",
    fullPage: true,
  });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/interviews");
  await expect(page.getByRole("heading", { name: "历史记录" })).toBeVisible();

  // A fresh interview ended during opening produces brief feedback without a score.
  const positions = await (await page.request.get("/api/v1/positions")).json();
  const target = await (
    await page.request.post("/api/v1/job-targets", {
      data: { position_id: positions.items[0].id },
    })
  ).json();
  const created = await page.request.post("/api/v1/interviews", {
    data: {
      job_target_id: target.id,
      resume_id: null,
      recruitment_stage: "campus",
      type: "general",
      duration_min: 15,
      difficulty: "junior",
      persona: "standard",
      answer_mode: "text",
      voice: "default",
    },
  });
  expect(created.ok()).toBe(true);
  const nextInterview = await created.json();
  await page.goto(`/room/${nextInterview.id}`);
  await expect(page.getByRole("button", { name: "只用文字作答" })).toBeEnabled({
    timeout: 20_000,
  });
  await page.getByRole("button", { name: "只用文字作答" }).click();
  await expect(page.getByLabel("我的回答", { exact: true })).toBeEnabled();
  await page
    .getByLabel("我的回答", { exact: true })
    .fill("这份没有提交的草稿必须被丢弃");
  await page.getByRole("button", { name: "结束面试", exact: true }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "结束面试", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "本场面试已结束" }),
  ).toBeVisible();
  await page.getByRole("link", { name: "查看评估报告" }).click();
  await expect(page.getByText("简短反馈", { exact: true })).toBeVisible({
    timeout: 20_000,
  });
  const brief = await (
    await page.request.get(`/api/v1/interviews/${nextInterview.id}/report`)
  ).json();
  expect(brief.overall_score).toBeNull();
  expect(
    brief.dimensions.every(
      (dimension: { score: number | null }) => dimension.score === null,
    ),
  ).toBe(true);
  const transcript = await (
    await page.request.get(`/api/v1/interviews/${nextInterview.id}/transcript`)
  ).json();
  expect(
    transcript.items.some((turn: { content: string }) =>
      turn.content.includes("没有提交的草稿"),
    ),
  ).toBe(false);
  expect(errors).toEqual([]);
});
