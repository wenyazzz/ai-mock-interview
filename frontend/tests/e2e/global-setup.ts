import { request, type FullConfig } from "@playwright/test";

export default async function setup(config: FullConfig) {
  const baseURL = config.projects[0].use.baseURL || "http://localhost:3000";
  const client = await request.newContext({ baseURL });
  const health = await (await client.get("/api/v1/health")).json();
  if (health.mock_llm !== true)
    throw new Error(
      "E2E 只允许在 MOCK_LLM=true 的独立测试部署上执行，请使用专用 PostgreSQL 测试库和 Redis。",
    );
  const status = await (await client.get("/api/v1/setup/status")).json();
  const username = process.env.E2E_USERNAME || "e2e_admin";
  const password = process.env.E2E_PASSWORD || "Interview2026!";
  if (!status.account_exists) {
    const response = await client.post("/api/v1/setup", {
      data: { username, password, nickname: "测试同学" },
    });
    if (!response.ok()) throw new Error("测试账号初始化失败");
  } else {
    const response = await client.post("/api/v1/auth/login", {
      data: { username, password },
    });
    if (!response.ok())
      throw new Error(
        "测试登录失败，请设置 E2E_USERNAME / E2E_PASSWORD 与测试部署一致。",
      );
  }
  const configs = await (await client.get("/api/v1/model-configs")).json();
  let provider = configs.items.find(
    (item: { preset: string }) => item.preset === "mock",
  );
  if (!provider) {
    const input = {
      name: "开发测试模型",
      preset: "mock",
      base_url: "http://mock.local/v1",
      api_key: "",
      model: "mock-model",
      context_window: null,
    };
    const result = await (
      await client.post("/api/v1/model-configs/test", { data: input })
    ).json();
    if (!result.ok) throw new Error("测试供应商不可用");
    provider = await (
      await client.post("/api/v1/model-configs", {
        data: { ...input, test_token: result.test_token },
      })
    ).json();
  }
  await client.put("/api/v1/model-assignments", {
    data: {
      assignments: {
        default: provider.id,
        interviewer: null,
        judge: null,
        reporter: null,
        parser: null,
      },
    },
  });
  await client.post("/api/v1/setup/complete");
  await client.dispose();
}
