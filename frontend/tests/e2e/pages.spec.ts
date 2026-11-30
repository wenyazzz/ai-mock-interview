import { expect, test, type Page } from "@playwright/test";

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

test("页面与四步向导保持真实数据及草稿", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await signIn(page);
  for (const tab of [
    "profile",
    "models",
    "speech",
    "prefs",
    "positions",
    "privacy",
  ]) {
    await page.goto(`/settings?tab=${tab}`);
    await expect(
      page.getByRole("heading", { name: "设置", exact: true }),
    ).toBeVisible();
    await expect(page.locator(".alert-danger")).toHaveCount(0);
  }
  await page.goto("/settings?tab=models");
  await page.getByRole("button", { name: "新增模型", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog.getByLabel("服务商预设")).toBeVisible();
  for (let index = 0; index < 12; index++) {
    await page.keyboard.press("Tab");
    expect(
      await page.evaluate(
        () => !!document.activeElement?.closest('[role="dialog"]'),
      ),
    ).toBe(true);
  }
  await page.keyboard.press("Escape");
  await expect(dialog).not.toBeVisible();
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
  await page.reload();
  await expect(page.getByText("后端开发工程师", { exact: true })).toBeVisible();
  await expect(page.getByText("不使用简历", { exact: true })).toBeVisible();
  await expect(
    page.getByText("综合面 · 15 分钟 · 基础", { exact: true }),
  ).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  for (const route of [
    "/dashboard",
    "/settings?tab=models",
    "/resumes",
    "/interviews",
    "/interviews/new?step=4",
  ]) {
    await page.goto(route);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(390);
  }
  expect(errors).toEqual([]);
});

test("公开隐私与条款可阅读", async ({ page }) => {
  await page.goto("/privacy");
  await expect(
    page.getByRole("heading", { name: "隐私说明", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText(/浏览器自带识别可能使用浏览器厂商/),
  ).toBeVisible();
  await page.getByRole("link", { name: "使用条款", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "使用条款", exact: true }),
  ).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
});
