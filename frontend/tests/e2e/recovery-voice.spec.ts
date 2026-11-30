import { expect, test, type Page } from "@playwright/test";

let activeInterview: string | null = null;
test.afterEach(async ({ page }) => {
  if (!activeInterview) return;
  await page.request
    .post(`/api/v1/interviews/${activeInterview}/end`, {
      data: { reason: "user_end" },
    })
    .catch(() => {});
  activeInterview = null;
});

async function login(page: Page) {
  await page.goto("/login");
  await page
    .getByLabel("用户名", { exact: true })
    .fill(process.env.E2E_USERNAME || "e2e_admin");
  await page
    .getByLabel("密码", { exact: true })
    .fill(process.env.E2E_PASSWORD || "Interview2026!");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page).toHaveURL(/\/dashboard/);
}
async function create(page: Page, answerMode: "text" | "voice") {
  const positions = await (await page.request.get("/api/v1/positions")).json();
  const target = await (
    await page.request.post("/api/v1/job-targets", {
      data: { position_id: positions.items[1].id },
    })
  ).json();
  const response = await page.request.post("/api/v1/interviews", {
    data: {
      job_target_id: target.id,
      recruitment_stage: "campus",
      type: "general",
      duration_min: 15,
      difficulty: "junior",
      persona: "standard",
      answer_mode: answerMode,
      voice: "default",
    },
  });
  expect(response.ok()).toBe(true);
  const interview = await response.json();
  activeInterview = interview.id;
  await page.goto(`/room/${interview.id}`);
  await expect(
    page.getByRole("button", { name: "开始面试", exact: true }),
  ).toBeEnabled({ timeout: 20_000 });
  return interview.id as string;
}
async function finish(page: Page) {
  await page.getByRole("button", { name: "结束面试", exact: true }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "结束面试", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "本场面试已结束" }),
  ).toBeVisible();
}

test("重连核对回执，并在一个项目后生成部分报告", async ({ page, context }) => {
  test.setTimeout(60_000);
  await login(page);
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
  const id = await create(page, "text");
  await page.getByRole("button", { name: "只用文字作答" }).click();
  await expect(page.getByLabel("我的回答", { exact: true })).toBeEnabled();
  await page
    .getByLabel("我的回答", { exact: true })
    .fill(
      "我是应届生，我做过课程项目，负责接口设计和测试，希望练习实际方案分析。",
    );
  await page.getByRole("button", { name: "提交回答", exact: true }).click();
  await expect(page.locator("h1.question")).not.toContainText("你好，我们");
  await expect(page.getByLabel("我的回答", { exact: true })).toBeEnabled();
  await page
    .getByLabel("我的回答", { exact: true })
    .fill(
      "我负责接口设计，比较了集中状态与分散状态，选择集中状态减少遗漏，用测试验证业务边界，并记录失败场景。",
    );
  const priorQuestion = await page.locator("h1.question").innerText();
  await page.getByRole("button", { name: "提交回答", exact: true }).click();
  await expect(page.locator("h1.question")).not.toHaveText(priorQuestion);
  await expect(page.getByLabel("我的回答", { exact: true })).toBeEnabled();
  const transcriptBefore = await (
    await page.request.get(`/api/v1/interviews/${id}/transcript`)
  ).json();
  const candidateCount = transcriptBefore.items.filter(
    (turn: { role: string }) => turn.role === "candidate",
  ).length;
  const question = await page.locator("h1.question").innerText();
  await context.setOffline(true);
  await page
    .getByLabel("我的回答", { exact: true })
    .fill("未提交的离线草稿")
    .catch(() => {});
  await context.setOffline(false);
  await page.reload();
  await expect(page.getByLabel("我的回答", { exact: true })).toBeEnabled({
    timeout: 20_000,
  });
  await expect(page.locator("h1.question")).toHaveText(question);
  const transcriptAfter = await (
    await page.request.get(`/api/v1/interviews/${id}/transcript`)
  ).json();
  expect(
    transcriptAfter.items.filter(
      (turn: { role: string }) => turn.role === "candidate",
    ).length,
  ).toBe(candidateCount);
  await page
    .getByLabel("我的回答", { exact: true })
    .fill(
      "我比较过不同管理方式，用边界测试确认集中管理不会遗漏状态。我负责测试与实现，并记录在假设变化时应重新验证的条件。",
    );
  await page.getByRole("button", { name: "提交回答", exact: true }).click();
  await expect(page.locator("h1.question")).not.toHaveText(question);
  await expect(page.getByLabel("我的回答", { exact: true })).toBeEnabled();
  await finish(page);
  await page.getByRole("link", { name: "查看评估报告" }).click();
  await expect(page.getByText("部分报告", { exact: true })).toBeVisible({
    timeout: 20_000,
  });
  const report = await (
    await page.request.get(`/api/v1/interviews/${id}/report`)
  ).json();
  expect(report.overall_score).toBeNull();
  expect(report.grade).toBeNull();
  expect(
    report.dimensions.some(
      (dimension: { assessment_status: string; score: number | null }) =>
        dimension.assessment_status === "not_assessed" &&
        dimension.score === null,
    ),
  ).toBe(true);
});

test.use({
  launchOptions: {
    args: [
      "--use-fake-device-for-media-stream",
      "--use-fake-ui-for-media-stream",
    ],
  },
});
test("服务端语音转写、回执后的录音上传与文字切换", async ({
  page,
  context,
}) => {
  test.setTimeout(60_000);
  await context.grantPermissions(["microphone"]);
  await login(page);
  const models = await (await page.request.get("/api/v1/model-configs")).json();
  await page.request.patch("/api/v1/me", {
    data: { settings: { save_audio: true, auto_record: false } },
  });
  await page.request.put("/api/v1/speech-settings", {
    data: {
      asr: "openai",
      tts: "disabled",
      asr_config_id: models.items[0].id,
      tts_config_id: null,
      asr_model: "whisper-1",
      tts_model: "tts-1",
      tts_voice: "alloy",
    },
  });
  const id = await create(page, "voice");
  await page.getByRole("button", { name: "开始面试", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "开始回答", exact: true }),
  ).toBeEnabled();
  await page.getByRole("button", { name: "开始回答", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "回答完毕", exact: true }),
  ).toBeVisible();
  await expect
    .poll(async () => await page.locator(".voice-transcript").innerText())
    .toContain("正在录音");
  await page.waitForTimeout(800);
  await page.getByRole("button", { name: "回答完毕", exact: true }).click();
  await expect(page.locator("h1.question")).not.toContainText("你好，我们");
  await expect
    .poll(async () => {
      const transcript = await (
        await page.request.get(`/api/v1/interviews/${id}/transcript`)
      ).json();
      return (
        transcript.items.find(
          (turn: { role: string }) => turn.role === "candidate",
        )?.audio_url || null
      );
    })
    .not.toBeNull();
  const transcript = await (
    await page.request.get(`/api/v1/interviews/${id}/transcript`)
  ).json();
  const voiceTurn = transcript.items.find(
    (turn: { role: string }) => turn.role === "candidate",
  );
  expect(voiceTurn.source).toBe("server_asr");
  expect((await page.request.get(voiceTurn.audio_url)).ok()).toBe(true);
  await page.getByRole("button", { name: "改用文字", exact: true }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "切换作答方式" })
    .click();
  await expect(page.getByLabel("我的回答", { exact: true })).toBeEnabled();
  await page
    .getByLabel("我的回答", { exact: true })
    .fill(
      "我在课程项目中负责功能实现，选择集中状态管理是为了减少遗漏，并用自动化测试验证边界。",
    );
  await page.getByRole("button", { name: "提交回答", exact: true }).click();
  await expect(page.getByLabel("我的回答", { exact: true })).toBeEnabled();
  await finish(page);
  await page.request.put("/api/v1/speech-settings", {
    data: {
      asr: "browser",
      tts: "browser",
      asr_config_id: null,
      tts_config_id: null,
      asr_model: "whisper-1",
      tts_model: "tts-1",
      tts_voice: "alloy",
    },
  });
});
