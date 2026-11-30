import "@/shared/assets/globals.css";
import { QueryProvider } from "@/shared/stores/QueryProvider";
import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
export const metadata: Metadata = {
  title: { default: "AI 模拟面试", template: "%s · AI 模拟面试" },
  description:
    "面向实习与校招的 AI 模拟面试，根据简历和目标岗位练习，获得有据可查的反馈。",
};
export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#4f46e5",
};
export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        <QueryProvider>{children}</QueryProvider>
      </body>
    </html>
  );
}
