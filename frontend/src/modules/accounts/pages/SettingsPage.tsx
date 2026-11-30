"use client";
import {
  PreferencesPanel,
  PrivacyPanel,
  ProfilePanel,
} from "@/modules/accounts/components/AccountPanels";

import {
  ArrowLeft,
  AudioLines,
  BriefcaseBusiness,
  FileText,
  Settings2,
  Shield,
  UserRound,
  Zap,
} from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { type ReactNode } from "react";

const tabs = [
  { id: "profile", label: "个人资料", icon: UserRound },
  { id: "models", label: "模型", icon: Zap },
  { id: "speech", label: "语音", icon: AudioLines },
  { id: "prefs", label: "面试偏好", icon: Settings2 },
  { id: "positions", label: "岗位与题库", icon: BriefcaseBusiness },
  { id: "privacy", label: "隐私与数据", icon: Shield },
];

export function SettingsPage({
  modelsPanel,
  speechPanel,
  positionsPanel,
}: {
  modelsPanel: ReactNode;
  speechPanel: ReactNode;
  positionsPanel: ReactNode;
}) {
  const search = useSearchParams();
  const router = useRouter();
  const tab = tabs.some((t) => t.id === search.get("tab"))
    ? search.get("tab")!
    : "profile";
  const returnParam = search.get("returnTo");
  const returnTo =
    returnParam &&
    /^\/(interviews\/new|interviews\/[a-zA-Z0-9-]+\/report|room\/[a-zA-Z0-9-]+|resumes\/[a-zA-Z0-9-]+)(?:\?|$)/.test(
      returnParam,
    )
      ? returnParam
      : null;
  return (
    <div className="page">
      <div className="page-head">
        <div>
          {returnTo && (
            <Link className="link-btn row small mb8" href={returnTo}>
              <ArrowLeft size={14} />
              {returnTo.startsWith("/resumes/")
                ? "返回简历"
                : `返回本次${returnTo.startsWith("/room/") ? "面试" : "设置"}`}
            </Link>
          )}
          <h1>设置</h1>
          <p>管理你的资料、模型连接和练习偏好。</p>
        </div>
        <Link className="btn btn-outline mobile-resume-link" href="/resumes">
          <FileText size={16} />
          我的简历
        </Link>
      </div>
      <div className="settings-layout">
        <nav className="side-menu" aria-label="设置分组">
          {tabs.map((item) => (
            <button
              className={tab === item.id ? "on" : ""}
              key={item.id}
              aria-current={tab === item.id ? "page" : undefined}
              onClick={() => {
                const next = new URLSearchParams(search.toString());
                next.set("tab", item.id);
                router.replace(`/settings?${next}`);
              }}
            >
              <item.icon size={17} />
              {item.label}
            </button>
          ))}
        </nav>
        <div className="settings-content">
          {tab === "profile" && <ProfilePanel />}
          {tab === "models" && modelsPanel}
          {tab === "speech" && speechPanel}
          {tab === "prefs" && <PreferencesPanel />}
          {tab === "positions" && positionsPanel}
          {tab === "privacy" && <PrivacyPanel />}
        </div>
      </div>
    </div>
  );
}
