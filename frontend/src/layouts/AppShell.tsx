"use client";
import { getMe, logout as logoutAccount } from "@/modules/accounts/api";
import { getModelAssignments } from "@/modules/model_config/api";

import { ErrorMessage, Loading } from "@/shared/components/ui";
import {
  getServerSessionStatus,
  getSessionStatus,
  subscribeSession,
} from "@/shared/stores/session";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BookOpen,
  Bot,
  ChevronDown,
  FileText,
  History,
  LayoutDashboard,
  LogOut,
  PlusCircle,
  Settings,
  Zap,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState, useSyncExternalStore, type ReactNode } from "react";

const navigation = [
  { href: "/dashboard", label: "工作台", icon: LayoutDashboard },
  { href: "/interviews/new", label: "新建面试", icon: PlusCircle },
  { href: "/interviews", label: "历史记录", icon: History },
  { href: "/resumes", label: "简历", icon: FileText },
  { href: "/knowledge", label: "知识库与题库", icon: BookOpen },
  { href: "/settings", label: "设置", icon: Settings },
];

export function AppShell({ children }: { children: ReactNode }) {
  const sessionStatus = useSyncExternalStore(
    subscribeSession,
    getSessionStatus,
    getServerSessionStatus,
  );
  const pathname = usePathname();
  const router = useRouter();
  const client = useQueryClient();
  const [menu, setMenu] = useState(false);
  const user = useQuery({
    queryKey: ["me"],
    queryFn: () => getMe(),
    retry: false,
  });
  const models = useQuery({
    queryKey: ["model-assignments"],
    queryFn: () => getModelAssignments(),
  });
  const defaultModel = models.data?.resolved.interviewer;
  const active = pathname.startsWith("/interviews/new")
    ? "/interviews/new"
    : pathname.startsWith("/interviews")
      ? "/interviews"
      : pathname.startsWith("/resumes")
        ? "/resumes"
        : pathname.startsWith("/knowledge")
          ? "/knowledge"
          : pathname.startsWith("/settings")
            ? "/settings"
            : "/dashboard";
  async function logout() {
    await logoutAccount();
    client.clear();
    router.replace("/login");
  }
  if (user.isPending) return <Loading />;
  if (user.error || sessionStatus === "expired")
    return (
      <div className="page">
        <ErrorMessage
          error={user.error || "登录已过期，请重新登录"}
          retry={() => user.refetch()}
        />
        <Link className="btn btn-primary mt16" href="/login">
          返回登录
        </Link>
      </div>
    );
  return (
    <div className="app">
      <aside className="sidebar">
        <Link className="brand" href="/dashboard">
          <span className="brand-mark">
            <Bot size={18} />
          </span>
          AI 模拟面试
        </Link>
        <nav aria-label="主导航">
          {navigation.map((item) => (
            <Link
              className={`nav-item ${active === item.href ? "on" : ""}`}
              key={item.href}
              href={item.href}
              aria-current={active === item.href ? "page" : undefined}
            >
              <item.icon size={18} />
              {item.label}
            </Link>
          ))}
        </nav>
        <div className="sidebar-foot">开源 · 本地部署</div>
      </aside>
      <div className="main">
        <header className="topbar">
          <div className="crumb">
            {navigation.find((item) => item.href === active)?.label}
          </div>
          <div className="row g12">
            <Link
              className={`quota ${!defaultModel ? "model-unconfigured" : ""}`}
              href="/settings?tab=models"
            >
              <Zap size={14} />
              <span>
                {defaultModel
                  ? `${defaultModel.model} · ${defaultModel.last_test?.ok ? "连接正常" : "待测试"}`
                  : "未配置模型"}
              </span>
            </Link>
            <div className="user-menu">
              <button
                type="button"
                className="user-chip"
                aria-expanded={menu}
                onClick={() => setMenu(!menu)}
              >
                <span className="avatar">
                  {user.data?.nickname?.slice(0, 1) || "我"}
                </span>
                <span>{user.data?.nickname}</span>
                <ChevronDown size={14} />
              </button>
              {menu && (
                <div className="user-popover">
                  <Link
                    href="/settings?tab=profile"
                    onClick={() => setMenu(false)}
                  >
                    <Settings size={16} />
                    个人设置
                  </Link>
                  <button onClick={logout}>
                    <LogOut size={16} />
                    退出登录
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>
        {children}
      </div>
      <nav className="mobile-nav" aria-label="移动导航">
        {navigation
          .filter((item) => item.href !== "/resumes")
          .map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className={active === item.href ? "on" : ""}
            >
              <item.icon size={21} />
              <span>
                {item.label === "新建面试"
                  ? "新建"
                  : item.href === "/knowledge"
                    ? "知识库"
                    : item.label === "历史记录"
                      ? "历史"
                      : item.label === "设置"
                        ? "我的"
                        : item.label}
              </span>
            </Link>
          ))}
      </nav>
    </div>
  );
}
