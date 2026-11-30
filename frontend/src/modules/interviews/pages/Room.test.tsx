// @vitest-environment jsdom

import { Room } from "@/modules/interviews/pages/Room";
import { request as api } from "@/shared/request";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/shared/request", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/shared/request")>()),
  request: vi.fn(),
}));
afterEach(cleanup);

describe("面试准备重新创建", () => {
  it.each(["failed", "cancelled", "expired"])(
    "%s 时携带原面试 ID 回到确认步骤",
    async (status) => {
      vi.mocked(api).mockImplementation((path) => {
        if (path === "/interviews/original-interview")
          return Promise.resolve({
            id: "original-interview",
            status,
            position_name: "后端开发工程师",
            recruitment_stage: "campus",
            type: "professional",
            duration_min: 30,
            difficulty: "junior",
            persona: "standard",
            answer_mode: "text",
          });
        if (path === "/me")
          return Promise.resolve({ settings: { save_audio: false } });
        return Promise.resolve({ tts: "disabled" });
      });
      const client = new QueryClient({
        defaultOptions: { queries: { retry: false } },
      });
      render(
        <QueryClientProvider client={client}>
          <Room id="original-interview" />
        </QueryClientProvider>,
      );
      const link = await screen.findByRole("link", { name: "重新创建" });
      const url = new URL(link.getAttribute("href")!, "http://localhost");
      expect(url.pathname).toBe("/interviews/new");
      expect(url.searchParams.get("repeat")).toBe("original-interview");
      expect(url.searchParams.get("step")).toBe("4");
    },
  );
});
