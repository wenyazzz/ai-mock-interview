import { createServer, type Server } from "node:http";
import { mkdir } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";

let supplier: Server;
let supplierURL = "";
const speechRequests: {
  path: string;
  body: Record<string, unknown>;
  authorization?: string;
}[] = [];

function wav() {
  const data = Buffer.alloc(48_044);
  data.write("RIFF");
  data.writeUInt32LE(data.length - 8, 4);
  data.write("WAVE", 8);
  data.write("fmt ", 12);
  data.writeUInt32LE(16, 16);
  data.writeUInt16LE(1, 20);
  data.writeUInt16LE(1, 22);
  data.writeUInt32LE(24_000, 24);
  data.writeUInt32LE(48_000, 28);
  data.writeUInt16LE(2, 32);
  data.writeUInt16LE(16, 34);
  data.write("data", 36);
  data.writeUInt32LE(data.length - 44, 40);
  return data;
}

test.beforeAll(async () => {
  supplier = createServer(async (request, response) => {
    if (request.url === "/v1/models") {
      response.setHeader("Content-Type", "application/json");
      response.end(
        JSON.stringify({
          data: [
            { id: "qa-chat", name: "本地聊天", context_window: 32_768 },
            { id: "qa-natural-voice", name: "中文合成模型" },
            { id: "qa-transcription", name: "中文识别模型" },
          ],
        }),
      );
      return;
    }
    if (request.url === "/v1/chat/completions") {
      response.setHeader("Content-Type", "text/event-stream");
      response.end(
        `data: ${JSON.stringify({ choices: [{ delta: { content: '{"ok":true}' } }] })}\n\ndata: [DONE]\n\n`,
      );
      return;
    }
    if (request.url === "/v1/audio/speech") {
      let content = "";
      for await (const chunk of request) content += chunk.toString();
      speechRequests.push({
        path: request.url,
        body: JSON.parse(content),
        authorization: request.headers.authorization,
      });
      response.setHeader("Content-Type", "audio/wav");
      response.end(wav());
      return;
    }
    response.statusCode = 404;
    response.setHeader("Content-Type", "application/json");
    response.end(
      JSON.stringify({ error: { message: "Unknown fixture endpoint" } }),
    );
  });
  await new Promise<void>((resolve) =>
    supplier.listen(0, "127.0.0.1", resolve),
  );
  const address = supplier.address();
  if (!address || typeof address === "string")
    throw new Error("本地测试服务未能启动");
  supplierURL = `http://127.0.0.1:${address.port}`;
});

test.afterAll(async () => {
  await new Promise<void>((resolve, reject) =>
    supplier.close((error) => (error ? reject(error) : resolve())),
  );
});

async function signIn(page: Page) {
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

test("自定义服务获取真实目录、搜索选择、测试后保存", async ({ page }) => {
  await signIn(page);
  await page.goto("/settings?tab=models");
  await page.getByRole("button", { name: "新增模型", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByLabel("服务商预设")).toHaveValue("custom");
  await expect(dialog.getByLabel("Base URL")).toHaveValue("");

  // Optionally exercise the user's actual local catalog; this never calls its chat endpoint.
  if (process.env.E2E_LOCAL_MODEL_URL) {
    await dialog.getByLabel("Base URL").fill(process.env.E2E_LOCAL_MODEL_URL);
    const models = page.waitForResponse((response) =>
      response.url().endsWith("/model-configs/discover"),
    );
    await dialog
      .getByRole("button", { name: "获取模型列表", exact: true })
      .click();
    const catalog = await (await models).json();
    expect(catalog.items.length).toBeGreaterThan(0);
    await expect(
      dialog.getByText(`从当前服务获取到 ${catalog.items.length} 个模型`),
    ).toBeVisible();
    await dialog.getByLabel("搜索模型名").fill(catalog.items[0].id);
    await dialog
      .getByLabel("模型名", { exact: true })
      .selectOption(catalog.items[0].id);
    await mkdir("test-results/visual", { recursive: true });
    await page.screenshot({
      path: "test-results/visual/real-local-model-catalog.png",
      fullPage: true,
    });
  }

  await dialog.getByLabel("配置名称").fill("本地自定义连接回归");
  await dialog.getByLabel("Base URL").fill(supplierURL);
  await dialog
    .getByRole("button", { name: "获取模型列表", exact: true })
    .click();
  await expect(dialog.getByLabel("Base URL")).toHaveValue(`${supplierURL}/v1`);
  await expect(dialog.getByText("从当前服务获取到 3 个模型")).toBeVisible();
  await dialog.getByLabel("搜索模型名").fill("qa-chat");
  await dialog.getByLabel("模型名", { exact: true }).selectOption("qa-chat");
  await expect(dialog.getByLabel("上下文长度（选填）")).toHaveValue("32768");
  await dialog.getByRole("button", { name: "测试连接", exact: true }).click();
  await expect(dialog.getByText(/连接成功 ·/)).toBeVisible();
  await dialog
    .getByRole("button", { name: "保存模型配置", exact: true })
    .click();
  await expect(dialog).not.toBeVisible();
  await expect(
    page.getByText("本地自定义连接回归", { exact: true }),
  ).toBeVisible();
  const configs = await (
    await page.request.get("/api/v1/model-configs")
  ).json();
  const saved = configs.items.find(
    (item: { name: string }) => item.name === "本地自定义连接回归",
  );
  expect(saved).toMatchObject({
    preset: "custom",
    base_url: `${supplierURL}/v1`,
    model: "qa-chat",
  });
  expect(saved.last_test.ok).toBe(true);
  await page.request.delete(`/api/v1/model-configs/${saved.id}`);
});

test("语音独立配置、试听和面试播报使用同一个模型与音色", async ({ page }) => {
  test.setTimeout(60_000);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await signIn(page);
  const previous = await (
    await page.request.get("/api/v1/speech-settings")
  ).json();
  const configsBefore = await (
    await page.request.get("/api/v1/model-configs")
  ).json();
  let interviewId: string | null = null;
  try {
    await page.goto("/settings?tab=speech");
    const section = page.getByRole("region", { name: "面试官播报" });
    await section.getByLabel("处理方式").selectOption("openai");
    await section.getByLabel("服务连接").selectOption("independent");
    await section.getByLabel("Base URL").fill(supplierURL);
    await section
      .getByLabel("API Key", { exact: true })
      .fill("fixture-speech-key");
    await section
      .getByRole("button", { name: "获取模型列表", exact: true })
      .click();
    await expect(section.getByLabel("Base URL")).toHaveValue(
      `${supplierURL}/v1`,
    );
    await section.getByLabel("搜索音频模型").fill("voice");
    await section
      .getByLabel("音频模型", { exact: true })
      .selectOption("qa-natural-voice");
    await section.getByLabel("音色", { exact: true }).selectOption("custom");
    await section.getByLabel("自定义音色 ID").fill("zh-natural-fixture");
    await section.getByLabel("语速", { exact: true }).fill("0.9");
    const previewResponse = page.waitForResponse((response) =>
      response.url().endsWith("/speech/synthesize"),
    );
    await section
      .getByRole("button", { name: "试听当前声音", exact: true })
      .click();
    expect((await previewResponse).ok()).toBe(true);
    expect(speechRequests.at(-1)).toMatchObject({
      body: {
        model: "qa-natural-voice",
        voice: "zh-natural-fixture",
        speed: 0.9,
      },
      authorization: "Bearer fixture-speech-key",
    });
    await page
      .getByRole("button", { name: "保存语音设置", exact: true })
      .click();
    await expect(page.getByText("已保存", { exact: true })).toBeVisible();
    await expect(section.getByLabel(/API Key/)).toHaveValue("");
    const saved = await (
      await page.request.get("/api/v1/speech-settings")
    ).json();
    expect(saved).toMatchObject({
      tts_config_id: null,
      tts_base_url: `${supplierURL}/v1`,
      tts_model: "qa-natural-voice",
      tts_voice: "zh-natural-fixture",
      tts_speed: 0.9,
      tts_api_key_last4: "-key",
    });
    expect(JSON.stringify(saved)).not.toContain("fixture-speech-key");
    expect(
      (await (await page.request.get("/api/v1/model-configs")).json()).items
        .length,
    ).toBe(configsBefore.items.length);

    await mkdir("test-results/visual", { recursive: true });
    await page.screenshot({
      path: "test-results/visual/independent-speech-desktop.png",
      fullPage: true,
    });
    await page.setViewportSize({ width: 390, height: 844 });
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(390);
    await page.screenshot({
      path: "test-results/visual/independent-speech-mobile.png",
      fullPage: true,
    });
    await page.setViewportSize({ width: 1440, height: 900 });

    const positions = await (
      await page.request.get("/api/v1/positions")
    ).json();
    const target = await (
      await page.request.post("/api/v1/job-targets", {
        data: { position_id: positions.items[0].id },
      })
    ).json();
    const interview = await (
      await page.request.post("/api/v1/interviews", {
        data: {
          job_target_id: target.id,
          recruitment_stage: "campus",
          type: "general",
          duration_min: 15,
          difficulty: "junior",
          persona: "standard",
          answer_mode: "text",
        },
      })
    ).json();
    interviewId = interview.id;
    await page.goto(`/room/${interview.id}`);
    await expect(
      page.getByRole("button", { name: "开始面试", exact: true }),
    ).toBeEnabled({ timeout: 20_000 });
    const lobbyPreview = page.waitForResponse((response) =>
      response.url().endsWith("/speech/synthesize"),
    );
    await page.getByRole("button", { name: "播放试听", exact: true }).click();
    expect((await lobbyPreview).ok()).toBe(true);
    await page.getByRole("button", { name: "能听到", exact: true }).click();
    await page
      .getByRole("button", { name: "只用文字作答", exact: true })
      .click();
    await expect(page.getByLabel("我的回答", { exact: true })).toBeEnabled();
    // Text mode skips automatic playback. Explicit replay exercises the same
    // frozen speech configuration without changing that mode's behavior.
    const questionAudio = page.waitForResponse((response) =>
      response.url().endsWith("/speech/synthesize"),
    );
    await page.getByRole("button", { name: "重听问题", exact: true }).click();
    expect((await questionAudio).ok()).toBe(true);
    expect(speechRequests.at(-1)).toMatchObject({
      body: {
        model: "qa-natural-voice",
        voice: "zh-natural-fixture",
        speed: 0.9,
      },
      authorization: "Bearer fixture-speech-key",
    });
    expect(errors).toEqual([]);
  } finally {
    if (interviewId)
      await page.request.post(`/api/v1/interviews/${interviewId}/end`, {
        data: { reason: "user_end" },
      });
    await page.request.put("/api/v1/speech-settings", { data: previous });
  }
});
