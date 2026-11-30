"use client";
import {
  clearPersonalData,
  createExport,
  deleteAccount,
  getExport,
  getMe,
  updateMe,
  changePassword as updatePassword,
} from "@/modules/accounts/api";
import type { User, UserSettings } from "@/modules/accounts/types";
import {
  ConfirmModal,
  ErrorMessage,
  Loading,
  Modal,
  Segments,
  Toggle,
} from "@/shared/components/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, LockKeyhole } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

export function ProfilePanel() {
  const client = useQueryClient();
  const user = useQuery({ queryKey: ["me"], queryFn: () => getMe() });
  const [profileDraft, setProfileDraft] = useState<{
    nickname: string;
    recruitment_stage: User["recruitment_stage"];
    target_city: string;
  } | null>(null);
  const form = profileDraft ?? {
    nickname: user.data?.nickname || "",
    recruitment_stage: user.data?.recruitment_stage || "campus",
    target_city: user.data?.target_city || "",
  };
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<unknown>();
  const [pwdOpen, setPwdOpen] = useState(false);
  const [pwd, setPwd] = useState({
    current_password: "",
    new_password: "",
    confirm: "",
  });
  function setForm(updater: (value: typeof form) => typeof form) {
    setProfileDraft(updater(form));
  }
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      if (!form.nickname.trim() || form.nickname.length > 20)
        throw new Error("昵称需要 1~20 个字");
      await updateMe(form);
      await client.invalidateQueries({ queryKey: ["me"] });
      setSaved(true);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  async function changePassword(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (pwd.new_password.length < 8) {
      setError(new Error("密码至少 8 位"));
      return;
    }
    if (pwd.new_password !== pwd.confirm) {
      setError(new Error("两次输入的密码不一致"));
      return;
    }
    setBusy(true);
    try {
      await updatePassword({
        old_password: pwd.current_password,
        new_password: pwd.new_password,
      });
      setPwdOpen(false);
      setPwd({ current_password: "", new_password: "", confirm: "" });
      setSaved(true);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  if (user.isPending) return <Loading />;
  return (
    <>
      <h2 className="settings-title">个人资料</h2>
      <section className="card card-pad">
        <form onSubmit={save}>
          <div className="row g16 mb24">
            <span className="avatar lg">
              {form.nickname.slice(0, 1) || "我"}
            </span>
            <div>
              <b>{user.data?.username}</b>
              <p className="hint">
                {user.data?.role === "admin" ? "本地管理员" : "本地账号"}
              </p>
            </div>
          </div>
          <div className="field">
            <label className="label" htmlFor="profile-nickname">
              昵称
            </label>
            <input
              id="profile-nickname"
              className="input"
              value={form.nickname}
              maxLength={20}
              onChange={(e) => {
                setForm((v) => ({ ...v, nickname: e.target.value }));
                setSaved(false);
              }}
            />
          </div>
          <div className="field">
            <label className="label" htmlFor="profile-stage">
              默认求职阶段
            </label>
            <select
              id="profile-stage"
              className="select"
              value={form.recruitment_stage}
              onChange={(e) =>
                setForm((v) => ({
                  ...v,
                  recruitment_stage: e.target
                    .value as User["recruitment_stage"],
                }))
              }
            >
              <option value="internship">实习</option>
              <option value="campus">校招</option>
            </select>
          </div>
          <div className="field">
            <label className="label" htmlFor="profile-city">
              目标城市（选填）
            </label>
            <input
              id="profile-city"
              className="input"
              value={form.target_city}
              maxLength={50}
              placeholder="如：上海、杭州"
              onChange={(e) =>
                setForm((v) => ({ ...v, target_city: e.target.value }))
              }
            />
          </div>
          <ErrorMessage error={error || user.error} />
          <div className="row between mt24">
            <button
              type="button"
              className="btn btn-outline"
              onClick={() => {
                setError(null);
                setPwdOpen(true);
              }}
            >
              <LockKeyhole size={16} />
              修改密码
            </button>
            <div className="row">
              {saved && (
                <span className="save-status" role="status">
                  已保存
                </span>
              )}
              <button className="btn btn-primary" disabled={busy}>
                {busy ? "保存中…" : "保存资料"}
              </button>
            </div>
          </div>
        </form>
      </section>
      <Modal
        open={pwdOpen}
        onOpenChange={setPwdOpen}
        title="修改密码"
        description="需要验证原密码。修改后其他登录会话会退出。"
      >
        <form onSubmit={changePassword}>
          {(
            [
              { key: "current_password", label: "原密码" },
              { key: "new_password", label: "新密码" },
              { key: "confirm", label: "确认新密码" },
            ] as const
          ).map((field) => (
            <div className="field" key={field.key}>
              <label className="label" htmlFor={field.key}>
                {field.label}
              </label>
              <input
                id={field.key}
                className="input"
                type="password"
                autoComplete={
                  field.key === "current_password"
                    ? "current-password"
                    : "new-password"
                }
                value={pwd[field.key]}
                onChange={(e) =>
                  setPwd((v) => ({ ...v, [field.key]: e.target.value }))
                }
              />
            </div>
          ))}
          <ErrorMessage error={error} />
          <div className="row end">
            <button className="btn btn-primary" disabled={busy}>
              修改密码
            </button>
          </div>
        </form>
      </Modal>
    </>
  );
}

export function PreferencesPanel() {
  const client = useQueryClient();
  const user = useQuery({ queryKey: ["me"], queryFn: () => getMe() });
  const [settingsDraft, setSettings] = useState<UserSettings | null>(null);
  const settings = settingsDraft ?? user.data?.settings;
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  async function updateAuto(value: boolean) {
    if (!settings) return;
    const before = settings;
    setSettings({ ...settings, auto_record: value });
    setError(null);
    try {
      await updateMe({ settings: { auto_record: value } });
      await client.invalidateQueries({ queryKey: ["me"] });
    } catch (e) {
      setSettings(before);
      setError(e);
    }
  }
  async function save() {
    if (!settings) return;
    setBusy(true);
    setError(null);
    try {
      await updateMe({ settings });
      await client.invalidateQueries({ queryKey: ["me"] });
      setSaved(true);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  if (!settings) return <Loading />;
  return (
    <>
      <h2 className="settings-title">面试偏好</h2>
      <section className="card card-pad">
        <div className="setting-row">
          <div>
            <b>自动开始收音</b>
            <p className="desc">
              问题播报结束后自动开始听你作答，关闭后由你点击开始。
            </p>
          </div>
          <Toggle
            label="自动开始收音"
            value={settings.auto_record}
            onChange={updateAuto}
          />
        </div>
        <div className="setting-row">
          <div>
            <b>静音自动提交</b>
            <p className="desc">
              检测到你开始说话后，连续静音达到设定时长才提交。
            </p>
          </div>
          <Segments
            label="静音时长"
            value={settings.silence_seconds}
            options={[2, 3, 4, 5].map((value) => ({
              value,
              label: `${value} 秒`,
            }))}
            onChange={(silence_seconds) => {
              setSettings({ ...settings, silence_seconds });
              setSaved(false);
            }}
          />
        </div>
        <div className="setting-row">
          <div>
            <b>默认作答方式</b>
            <p className="desc">每次新建面试时沿用，面试中仍可切换。</p>
          </div>
          <Segments
            label="默认作答方式"
            value={settings.default_answer_mode}
            options={[
              { value: "voice", label: "语音" },
              { value: "text", label: "文字" },
            ]}
            onChange={(default_answer_mode) => {
              setSettings({ ...settings, default_answer_mode });
              setSaved(false);
            }}
          />
        </div>
        <div className="setting-row">
          <div>
            <b>默认时长</b>
            <p className="desc">达到考察要求后可以提前结束。</p>
          </div>
          <Segments
            label="默认时长"
            value={settings.default_duration}
            options={([15, 30, 45] as const).map((value) => ({
              value,
              label: `${value} 分钟`,
            }))}
            onChange={(default_duration) => {
              setSettings({ ...settings, default_duration });
              setSaved(false);
            }}
          />
        </div>
        <ErrorMessage error={error} />
        <div className="row end mt24">
          {saved && (
            <span className="save-status" role="status">
              已保存
            </span>
          )}
          <button className="btn btn-primary" disabled={busy} onClick={save}>
            保存偏好
          </button>
        </div>
      </section>
    </>
  );
}

export function PrivacyPanel() {
  const client = useQueryClient();
  const router = useRouter();
  const user = useQuery({ queryKey: ["me"], queryFn: () => getMe() });
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [confirm, setConfirm] = useState<"data" | "account" | null>(null);
  const [password, setPassword] = useState("");
  const [audioDraft, setSaveAudio] = useState<boolean | null>(null);
  const saveAudio = audioDraft ?? user.data?.settings.save_audio ?? true;
  const [cleared, setCleared] = useState(false);
  const task = useQuery({
    queryKey: ["data-export"],
    queryFn: () => getExport(),
    enabled: exporting,
    refetchInterval: (query) =>
      query.state.data?.status === "ready" ||
      query.state.data?.status === "failed"
        ? false
        : 2000,
  });
  async function toggle(value: boolean) {
    const old = saveAudio;
    setSaveAudio(value);
    try {
      await updateMe({ settings: { save_audio: value } });
      await client.invalidateQueries({ queryKey: ["me"] });
    } catch (e) {
      setSaveAudio(old);
      setError(e);
    }
  }
  async function beginExport() {
    setBusy(true);
    setError(null);
    try {
      await createExport();
      setExporting(true);
      await client.invalidateQueries({ queryKey: ["data-export"] });
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  async function remove() {
    setBusy(true);
    setError(null);
    try {
      if (!password) throw new Error("请输入密码确认。");
      await (confirm === "data"
        ? clearPersonalData({ password })
        : deleteAccount({ password }));
      setConfirm(null);
      setPassword("");
      if (confirm === "account") {
        client.clear();
        router.replace("/setup");
      } else {
        setCleared(true);
        await client.invalidateQueries();
      }
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <h2 className="settings-title">隐私与数据</h2>
      <section className="card card-pad">
        <div className="setting-row">
          <div>
            <b>保存面试录音</b>
            <p className="desc">用于报告回放，录音默认保存 30 天。</p>
          </div>
          <Toggle
            value={saveAudio ?? true}
            onChange={toggle}
            label="保存面试录音"
          />
        </div>
        {saveAudio === false && (
          <p className="hint">
            之后的面试不再保存录音。已保存的录音可以在历史记录里逐场删除。
          </p>
        )}
        <div className="setting-row">
          <div>
            <b>哪些内容会发送到模型服务</b>
            <p className="desc">
              脱敏的简历经历、目标岗位和已提交回答会发送到你配置的服务。Key
              仅用于后端连接，导出不包含密钥。
            </p>
          </div>
        </div>
        <div className="setting-row">
          <div>
            <b>导出个人数据</b>
            <p className="desc">
              包含个人资料、简历、面试、报告和可用录音。下载链接 24 小时有效。
            </p>
          </div>
          <button
            className="btn btn-outline"
            disabled={
              busy ||
              (exporting &&
                !["ready", "failed"].includes(task.data?.status || ""))
            }
            onClick={beginExport}
          >
            <Download size={15} />
            导出数据
          </button>
        </div>
        {exporting && (
          <div className="mt12" role="status">
            {task.data?.status === "ready" && task.data.download_url ? (
              <a className="btn btn-primary" href={task.data.download_url}>
                下载个人数据
              </a>
            ) : task.data?.status === "failed" ? (
              <p className="bad">导出失败，请重新导出。</p>
            ) : (
              <p className="muted">正在打包数据…</p>
            )}
          </div>
        )}
        <ErrorMessage error={error || task.error} />
      </section>
      <section className="card card-pad danger-zone mt24">
        <h2>删除个人数据</h2>
        <p className="small muted mt8">
          删除会立即清理简历、面试对话、录音和报告，无法恢复。
        </p>
        <div className="row wrap mt16">
          <button
            className="btn btn-danger-outline"
            onClick={() => {
              setError(null);
              setPassword("");
              setConfirm("data");
            }}
          >
            清空个人练习数据
          </button>
          <button
            className="btn btn-danger"
            onClick={() => {
              setError(null);
              setPassword("");
              setConfirm("account");
            }}
            disabled={user.data?.role === "admin"}
          >
            删除账号
          </button>
        </div>
        {user.data?.role === "admin" && (
          <p className="hint mt12">
            最后一个管理员账号不能删除。你可以清空自己的练习数据，或逐条删除简历和面试。
          </p>
        )}
        {cleared && <p className="save-status mt12">个人练习数据已清空。</p>}
      </section>
      <ConfirmModal
        open={!!confirm}
        onOpenChange={(open) => !open && setConfirm(null)}
        title={confirm === "data" ? "清空个人练习数据？" : "删除账号？"}
        description={
          confirm === "data"
            ? "将立即删除你的简历、面试、录音、报告和快照。账号与模型配置保留。"
            : "将立即删除账号及所有个人资料、简历、面试、录音和报告，无法恢复。"
        }
        confirmText={confirm === "data" ? "清空练习数据" : "删除账号及数据"}
        onConfirm={remove}
        busy={busy}
        error={error}
      >
        <div className="field">
          <label className="label" htmlFor="delete-password">
            输入密码确认
          </label>
          <input
            id="delete-password"
            className="input"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </div>
      </ConfirmModal>
    </>
  );
}
