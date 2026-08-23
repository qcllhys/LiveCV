import type { Metadata } from "next";
import "./globals.css";
import "./theme-v13.css";

export const metadata: Metadata = {
  title: "LiveCV v1.3 · AI 简历与面试工作台",
  description: "对话生成简历，创建隔离 RAG 和可追溯候选人 Agent",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
