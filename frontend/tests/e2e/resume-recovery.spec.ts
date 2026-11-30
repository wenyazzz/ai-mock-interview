import { createServer, type Server } from "node:http";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { execFileSync } from "node:child_process";
import { expect, test } from "@playwright/test";

test("失败的简历复用原文件重新解析并核对，不需要向量模型", async ({ page }) => {
  let supplier: Server | undefined;
  let resumeId: string | undefined;
  let configId: string | undefined;
  let failRequests = true;
  const directory = await mkdtemp(join(tmpdir(), "resume-browser-recovery-"));
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const calls: { max_tokens: number; stream: boolean }[] = [];
  await page.goto("/login");
  await page
    .getByLabel("用户名", { exact: true })
    .fill(process.env.E2E_USERNAME || "e2e_admin");
  await page
    .getByLabel("密码", { exact: true })
    .fill(process.env.E2E_PASSWORD || "Interview2026!");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page).toHaveURL(/\/dashboard/);
  const previous = await (
    await page.request.get("/api/v1/model-assignments")
  ).json();
  try {
    supplier = createServer(async (request, response) => {
      let body = "";
      for await (const chunk of request) body += chunk.toString();
      const input = JSON.parse(body);
      calls.push({ max_tokens: input.max_tokens, stream: input.stream });
      response.setHeader("Content-Type", "application/json");
      if (failRequests) {
        response.statusCode = 503;
        response.end(
          JSON.stringify({ error: { message: "Fixture unavailable" } }),
        );
        return;
      }
      response.end(
        JSON.stringify({
          choices: [
            {
              message: {
                content: JSON.stringify({
                  education: [
                    {
                      school: "Recovery University",
                      major: "Computer Science",
                      degree: "Bachelor",
                      start: "2022",
                      end: "2026",
                    },
                  ],
                  internships: [],
                  projects: [
                    {
                      type: "project",
                      name: "Course platform",
                      role: "Developer",
                      start: "2025",
                      end: "2025",
                      description: "Implemented and tested course APIs",
                      tech_stack: ["Python"],
                      outcomes: "Validated concurrent registration",
                    },
                  ],
                  skills: ["Python", "SQL"],
                }),
              },
            },
          ],
          usage: { prompt_tokens: 400, completion_tokens: 3500 },
        }),
      );
    });
    await new Promise<void>((resolve) =>
      supplier!.listen(0, "127.0.0.1", resolve),
    );
    const address = supplier.address();
    if (!address || typeof address === "string")
      throw new Error("测试模型启动失败");
    const config = await (
      await page.request.post("/api/v1/model-configs", {
        data: {
          name: "Resume recovery HTTP fixture",
          preset: "custom",
          base_url: `http://127.0.0.1:${address.port}/v1`,
          model: "resume-fixture",
        },
      })
    ).json();
    configId = config.id;
    await page.request.put("/api/v1/model-assignments", {
      data: { assignments: { parser: config.id } },
    });
    const file = join(directory, "student.pdf");
    execFileSync(
      "./.venv/bin/python",
      [
        "-c",
        "import sys,pymupdf; doc=pymupdf.open(); page=doc.new_page(); page.insert_textbox(pymupdf.Rect(72,72,500,400), 'Recovery University. Computer Science. Course platform. Implemented and tested course APIs with Python and SQL. Compared solutions and validated concurrent registration in a course project.'); doc.save(sys.argv[1])",
        file,
      ],
      { cwd: join(process.cwd(), "..", "backend") },
    );
    await page.goto("/resumes");
    const uploaded = page.waitForResponse(
      (response) =>
        response.url().endsWith("/api/v1/resumes") &&
        response.request().method() === "POST",
    );
    await page.getByLabel("上传简历", { exact: true }).setInputFiles(file);
    const consent = page.getByRole("button", {
      name: "同意并上传",
      exact: true,
    });
    if (await consent.isVisible()) await consent.click();
    const result = await (await uploaded).json();
    resumeId = result.id;
    await expect
      .poll(
        async () =>
          (
            await (
              await page.request.get(`/api/v1/resumes/${result.id}`)
            ).json()
          ).parse_status,
      )
      .toBe("failed");
    const sourceBefore = await (
      await page.request.get(`/api/v1/resumes/${result.id}/file`)
    ).body();
    const countBefore = (
      await (await page.request.get("/api/v1/resumes")).json()
    ).items.length;
    await page.goto(`/resumes/${result.id}`);
    await expect(
      page.getByRole("heading", { name: "简历暂时未能解析" }),
    ).toBeVisible();
    await expect(page.getByText(/不需要.*Embedding/)).toBeVisible();
    failRequests = false;
    await page.getByRole("button", { name: "重新解析", exact: true }).click();
    await expect(page.getByLabel("学校", { exact: true })).toHaveValue(
      "Recovery University",
      {
        timeout: 15_000,
      },
    );
    await expect(page.getByLabel("名称", { exact: true })).toHaveValue(
      "Course platform",
    );
    const restored = await (
      await page.request.get(`/api/v1/resumes/${result.id}`)
    ).json();
    expect(restored).toMatchObject({
      id: result.id,
      parse_status: "parsed",
      version: 2,
      error_message: null,
    });
    expect(
      (await (await page.request.get("/api/v1/resumes")).json()).items.length,
    ).toBe(countBefore);
    expect(
      (
        await (
          await page.request.get(`/api/v1/resumes/${result.id}/file`)
        ).body()
      ).equals(sourceBefore),
    ).toBe(true);
    expect(sourceBefore.equals(await readFile(file))).toBe(true);
    expect(
      calls.every((call) => call.max_tokens === 8192 && call.stream === false),
    ).toBe(true);
    await page.setViewportSize({ width: 390, height: 844 });
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(390);
    await page.getByRole("button", { name: "确认无误", exact: true }).click();
    await expect(page).toHaveURL(/\/resumes$/);
    expect(
      (await (await page.request.get(`/api/v1/resumes/${result.id}`)).json())
        .parse_status,
    ).toBe("confirmed");
    expect(errors).toEqual([]);
  } finally {
    if (resumeId) await page.request.delete(`/api/v1/resumes/${resumeId}`);
    await page.request.put("/api/v1/model-assignments", {
      data: { assignments: previous.assignments },
    });
    if (configId)
      await page.request.delete(`/api/v1/model-configs/${configId}`);
    if (supplier)
      await new Promise<void>((resolve) => supplier!.close(() => resolve()));
    await rm(directory, { recursive: true, force: true });
  }
});
