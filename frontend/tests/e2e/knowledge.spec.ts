import { expect, test } from "@playwright/test";

test.use({ actionTimeout: 10_000 });

const e2ePassword = process.env.E2E_PASSWORD || "Interview2026!";

test("知识资料到审核题库的完整流程", async ({ page }, testInfo) => {
  test.setTimeout(120_000);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/login");
  await page
    .getByLabel("用户名", { exact: true })
    .fill(process.env.E2E_USERNAME || "e2e_admin");
  await page.getByLabel("密码", { exact: true }).fill(e2ePassword);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page).toHaveURL(/\/dashboard/);
  await page.goto("/knowledge");
  await page
    .getByRole("button", { name: "创建知识库", exact: true })
    .first()
    .click();
  await page
    .getByLabel("名称", { exact: true })
    .fill(`浏览器验收资料 ${Date.now()}`);
  await page
    .getByLabel("说明", { exact: true })
    .fill("验证上传、资料问答、草稿审核与面试选择。");
  await page.getByRole("button", { name: "保存知识库" }).click();
  await expect(page).toHaveURL(/\/knowledge\/[^/]+$/);
  const baseId = new URL(page.url()).pathname.split("/").pop()!;
  try {
    await page.getByRole("button", { name: "添加资料", exact: true }).click();
    await page.getByRole("button", { name: "粘贴文本", exact: true }).click();
    await page.getByLabel("资料标题", { exact: true }).fill("事务隔离验收资料");
    await page
      .getByLabel("正文", { exact: true })
      .fill(
        "事务隔离控制并发事务中数据的可见性。可重复读保证同一事务中的一致性读取基于同一快照。具体异常需要结合数据库的隔离实现和锁行为判断。验证时应使用两个独立连接，记录事务开始、提交与查询的顺序。",
      );
    await page.getByLabel("适用版本（可选）").fill("验收示例 v1");
    await page.getByLabel("许可或授权说明（可选）").fill("原创测试资料");
    await page
      .getByRole("button", { name: "添加资料", exact: true })
      .last()
      .click();
    await expect(
      page.getByRole("button", { name: "事务隔离验收资料", exact: true }),
    ).toBeVisible();

    await page.getByRole("button", { name: "添加资料", exact: true }).click();
    await page.getByLabel(/资料文件/).setInputFiles({
      name: "retry.md",
      mimeType: "text/markdown",
      buffer: Buffer.from(
        "# 重试与幂等\n请求超时并不代表服务端没有执行。带副作用的请求重试需要幂等键或结果查询，避免重复创建订单。",
      ),
    });
    await page
      .getByRole("button", { name: "添加资料", exact: true })
      .last()
      .click();
    await expect(
      page.getByRole("button", { name: "retry.md", exact: true }),
    ).toBeVisible();
    await page.getByRole("button", { name: "retry.md", exact: true }).click();
    await expect(page.getByText(/带副作用的请求重试需要幂等键/)).toBeVisible();
    await page.getByRole("button", { name: "关闭弹窗" }).click();

    await page.getByLabel("检索资料内容").fill("事务隔离");
    await page.getByRole("button", { name: "检索", exact: true }).click();
    await expect(page.getByText(/找到 \d+ 个相关片段/)).toBeVisible();
    await page.getByRole("tab", { name: "资料问答", exact: true }).click();
    await page.getByLabel("你的问题").fill("事务隔离如何控制并发读取？");
    await page.getByRole("button", { name: "查阅资料并回答" }).click();
    await expect(
      page.getByRole("heading", { name: "本次引用的资料" }),
    ).toBeVisible();
    await page.getByText(/\[1\] 事务隔离验收资料/).click();
    await page.getByRole("button", { name: "查看完整资料" }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.getByRole("button", { name: "关闭弹窗" }).click();

    await page.getByRole("tab", { name: "题库", exact: true }).click();
    await page.getByRole("button", { name: "从资料生成" }).click();
    await page.getByLabel("生成数量", { exact: true }).fill("2");
    await page.getByRole("button", { name: "生成草稿题" }).click();
    await expect(page.getByText("已生成 2 道草稿题")).toBeVisible({
      timeout: 30_000,
    });
    await expect(page.getByRole("button", { name: "审核并启用" })).toHaveCount(
      2,
    );
    await page.getByRole("button", { name: "审核并启用" }).first().click();
    await expect(page.getByRole("button", { name: "确认启用" })).toBeDisabled();
    await page.getByRole("checkbox").check();
    await page.getByRole("button", { name: "确认启用" }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(
      page.locator(".badge-success").filter({ hasText: "已启用" }),
    ).toBeVisible();
    await page.getByLabel("题目状态").selectOption("active");
    await expect(
      page.getByRole("button", { name: "停用", exact: true }),
    ).toHaveCount(1);
    await page
      .getByRole("button", { name: "编辑", exact: true })
      .last()
      .click();
    await page
      .getByRole("textbox", { name: "参考答案", exact: true })
      .fill("审核后的参考答案：应结合事务可见性及具体数据库实现解释。");
    await page.getByRole("button", { name: "保存草稿" }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(
      page.getByRole("heading", { name: "没有符合条件的题目" }),
    ).toBeVisible();
    await page.getByLabel("题目状态").selectOption("draft");
    await expect(page.getByRole("button", { name: "审核并启用" })).toHaveCount(
      2,
    );

    await page.getByRole("tab", { name: "题库", exact: true }).focus();
    await page.keyboard.press("ArrowRight");
    await expect(
      page.getByRole("tab", { name: "资料问答", exact: true }),
    ).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("ArrowLeft");
    await expect(
      page.getByRole("tab", { name: "题库", exact: true }),
    ).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("button", { name: "审核并启用" })).toHaveCount(
      2,
    );
    for (const width of [1440, 390, 320]) {
      await page.setViewportSize({ width, height: 900 });
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
      ).toBeLessThanOrEqual(width);
    }
    await page.screenshot({
      path: testInfo.outputPath("knowledge-mobile.png"),
      fullPage: true,
    });
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.getByRole("button", { name: "查看答案与依据" }).first().click();
    await page.screenshot({
      path: testInfo.outputPath("knowledge-desktop.png"),
      fullPage: true,
    });
    expect(errors).toEqual([]);
  } finally {
    await page.request
      .delete(`/api/v1/knowledge-bases/${baseId}`, { timeout: 5000 })
      .catch(() => undefined);
  }
});
