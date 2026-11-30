"use client";
import { createSetupAccount, login } from "@/modules/accounts/api";

import { completeSetup, getMe, getSetupStatus } from "@/modules/accounts/api";
import {
  listModelConfigs,
  setModelAssignments,
  testModelConfig,
} from "@/modules/model_config/api";

import type { SetupModelFormProps } from "@/modules/model_config/types";
import "@/shared/assets/pages.css";
import { ErrorMessage, Loading, Modal } from "@/shared/components/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bot,
  Check,
  Eye,
  EyeOff,
  LoaderCircle,
  LockKeyhole,
} from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import type { ComponentType } from "react";
import { useEffect, useState } from "react";
import { z } from "zod";

const accountSchema = z.object({
  username: z
    .string()
    .regex(
      /^[a-zA-Z0-9_]{3,32}$/,
      "用户名需要 3~32 位，只能用字母、数字和下划线",
    ),
  password: z.string().min(8, "密码至少 8 位"),
  nickname: z.string().min(1, "请填写昵称").max(20, "昵称最多 20 个字"),
});

export function AuthPage({
  setup = false,
  ModelSetupForm,
}: {
  setup?: boolean;
  ModelSetupForm?: ComponentType<SetupModelFormProps>;
}) {
  const router = useRouter();
  const search = useSearchParams();
  const client = useQueryClient();
  const status = useQuery({
    queryKey: ["setup-status"],
    queryFn: () => getSetupStatus(),
    retry: false,
  });
  const user = useQuery({
    queryKey: ["setup-me"],
    queryFn: () => getMe(),
    enabled:
      setup && !!status.data?.account_exists && !status.data?.setup_completed,
    retry: false,
  });
  const providers = useQuery({
    queryKey: ["model-configs"],
    queryFn: () => listModelConfigs(),
    enabled: setup && !!user.data,
    retry: false,
  });
  const [account, setAccount] = useState({
    username: "",
    password: "",
    nickname: "",
    confirm: "",
  });
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [forgot, setForgot] = useState(false);
  useEffect(() => {
    if (!status.data) return;
    if (!setup && !status.data.account_exists) router.replace("/setup");
    if (setup && status.data.setup_completed) router.replace("/dashboard");
  }, [router, setup, status.data]);
  useEffect(() => {
    if (setup && user.isError && status.data?.account_exists)
      router.replace("/login?redirect=%2Fsetup");
  }, [router, setup, user.isError, status.data]);
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    if (setup) {
      const valid = accountSchema.safeParse(account);
      if (!valid.success) {
        setErrors(
          Object.fromEntries(
            valid.error.issues.map((i) => [i.path[0], i.message]),
          ),
        );
        return;
      }
      if (account.confirm !== account.password) {
        setErrors({ confirm: "两次输入的密码不一致" });
        return;
      }
    } else if (!account.username || !account.password) {
      setErrors({ form: "请填写用户名和密码" });
      return;
    }
    setErrors({});
    setBusy(true);
    try {
      const result = await (setup
        ? createSetupAccount({
            username: account.username,
            password: account.password,
            nickname: account.nickname,
          })
        : login({ username: account.username, password: account.password }));
      client.setQueryData(["me"], result);
      if (setup) {
        client.setQueryData(["setup-me"], result);
        await status.refetch();
      } else {
        const next = search.get("redirect");
        router.replace(
          next && next.startsWith("/") && !next.startsWith("//")
            ? next
            : "/dashboard",
        );
      }
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  async function complete() {
    setBusy(true);
    setError(null);
    try {
      await completeSetup({ skip_model: true });
      await client.invalidateQueries({ queryKey: ["setup-status"] });
      await client.invalidateQueries({ queryKey: ["model-assignments"] });
      router.replace("/dashboard");
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  const modelStep = setup && status.data?.account_exists;
  return (
    <main className="auth-page">
      <div className="auth-brand">
        <span className="brand-mark">
          <Bot size={22} />
        </span>
        <span>AI 模拟面试</span>
      </div>
      <div className={`auth-card ${modelStep ? "auth-model" : ""}`}>
        {status.isPending ? (
          <Loading />
        ) : status.error ? (
          <ErrorMessage error={status.error} retry={() => status.refetch()} />
        ) : (
          <>
            <div className="center mb24">
              <div className="auth-icon">
                {setup ? <Check size={24} /> : <LockKeyhole size={24} />}
              </div>
              <h1>
                {setup
                  ? modelStep
                    ? "配置你的第一个模型"
                    : "欢迎使用 AI 模拟面试"
                  : "登录你的本地账号"}
              </h1>
              <p className="muted mt8">
                {setup
                  ? modelStep
                    ? "接入自己的模型，让面试官根据你的经历提问。"
                    : "创建本地管理员账号，开始有针对性的面试练习。"
                  : "继续练习，查看你的面试记录与反馈。"}
              </p>
            </div>
            {setup && (
              <div className="auth-steps mb24">
                <span className={!modelStep ? "active" : "done"}>
                  ① 创建账号
                </span>
                <span className={modelStep ? "active" : ""}>② 配置模型</span>
                <span>③ 开始练习</span>
              </div>
            )}
            {modelStep ? (
              user.isPending ? (
                <Loading text="正在恢复初始化…" />
              ) : (
                <>
                  <div className="alert alert-info mb16">
                    <Check size={18} />
                    <span>账号已创建。刷新页面后可以从这里继续。</span>
                  </div>
                  {providers.data?.items.length ? (
                    <>
                      <div className="card card-pad mb16">
                        <b>已保存的模型</b>
                        {providers.data.items.map((p) => (
                          <div className="row between mt12" key={p.id}>
                            <div>
                              <b>{p.name}</b>
                              <p className="small muted">
                                {p.model}
                                {p.api_key_last4
                                  ? ` · Key 尾号 ${p.api_key_last4}`
                                  : ""}
                              </p>
                            </div>
                            <span
                              className={`badge ${p.last_test?.ok ? "badge-success" : "badge-warning"}`}
                            >
                              {p.last_test?.ok ? "连接通过" : "待测试"}
                            </span>
                          </div>
                        ))}
                      </div>
                      <button
                        className="btn btn-primary auth-submit"
                        disabled={busy}
                        onClick={async () => {
                          try {
                            const provider = providers.data?.items[0];
                            if (!provider) return;
                            setBusy(true);
                            const test = await testModelConfig({
                              id: provider.id,
                            });
                            if (!test.ok) throw new Error(test.message);
                            await setModelAssignments({
                              assignments: {
                                default: provider.id,
                                interviewer: null,
                                judge: null,
                                reporter: null,
                                parser: null,
                              },
                            });
                            await complete();
                          } catch (e) {
                            setError(e);
                            setBusy(false);
                          }
                        }}
                      >
                        使用已保存模型并完成初始化
                      </button>
                      <details className="mt16">
                        <summary className="link-btn">添加另一个模型</summary>
                        <div className="mt16">
                          {ModelSetupForm && (
                            <ModelSetupForm
                              initializeDefault
                              onSaved={complete}
                              submitText="保存并完成初始化"
                            />
                          )}
                        </div>
                      </details>
                    </>
                  ) : (
                    ModelSetupForm && (
                      <ModelSetupForm
                        initializeDefault
                        onSaved={complete}
                        submitText="保存并完成初始化"
                      />
                    )
                  )}
                  <ErrorMessage error={error} />
                  <div className="center mt24">
                    <button
                      className="link-btn"
                      type="button"
                      disabled={busy}
                      onClick={complete}
                    >
                      稍后配置，先进入工作台
                    </button>
                    <p className="hint mt8">配置可用模型后才能创建面试。</p>
                  </div>
                </>
              )
            ) : (
              <form onSubmit={submit} noValidate>
                <div className="field">
                  <label className="label" htmlFor="username">
                    用户名
                  </label>
                  <input
                    id="username"
                    className={`input ${errors.username ? "invalid" : ""}`}
                    autoComplete="username"
                    placeholder="字母、数字或下划线"
                    value={account.username}
                    onChange={(e) =>
                      setAccount((v) => ({ ...v, username: e.target.value }))
                    }
                  />
                  {errors.username && (
                    <span className="err">{errors.username}</span>
                  )}
                </div>
                {setup && (
                  <div className="field">
                    <label className="label" htmlFor="nickname">
                      昵称
                    </label>
                    <input
                      id="nickname"
                      className="input"
                      autoComplete="nickname"
                      placeholder="面试官如何称呼你"
                      value={account.nickname}
                      onChange={(e) =>
                        setAccount((v) => ({ ...v, nickname: e.target.value }))
                      }
                    />
                    {errors.nickname && (
                      <span className="err">{errors.nickname}</span>
                    )}
                  </div>
                )}
                <div className="field">
                  <label className="label" htmlFor="password">
                    密码
                  </label>
                  <div className="password-field">
                    <input
                      id="password"
                      className="input"
                      type={show ? "text" : "password"}
                      autoComplete={setup ? "new-password" : "current-password"}
                      placeholder={setup ? "至少 8 位" : "输入密码"}
                      value={account.password}
                      onChange={(e) =>
                        setAccount((v) => ({ ...v, password: e.target.value }))
                      }
                    />
                    <button
                      type="button"
                      aria-label={show ? "隐藏密码" : "显示密码"}
                      onClick={() => setShow(!show)}
                    >
                      {show ? <EyeOff size={17} /> : <Eye size={17} />}
                    </button>
                  </div>
                  {errors.password && (
                    <span className="err">{errors.password}</span>
                  )}
                </div>
                {setup && (
                  <div className="field">
                    <label className="label" htmlFor="confirm">
                      确认密码
                    </label>
                    <input
                      id="confirm"
                      className="input"
                      type="password"
                      autoComplete="new-password"
                      placeholder="再次输入密码"
                      value={account.confirm}
                      onChange={(e) =>
                        setAccount((v) => ({ ...v, confirm: e.target.value }))
                      }
                    />
                    {errors.confirm && (
                      <span className="err">{errors.confirm}</span>
                    )}
                  </div>
                )}
                {errors.form && <p className="err mb12">{errors.form}</p>}
                <ErrorMessage error={error} />
                <button
                  className="btn btn-primary auth-submit mt16"
                  type="submit"
                  disabled={busy}
                >
                  {busy && <LoaderCircle size={17} className="spin" />}
                  {setup ? "创建账号，下一步" : "登录"}
                </button>
                {!setup && (
                  <div className="center mt16">
                    <button
                      type="button"
                      className="link-btn small"
                      onClick={() => setForgot(true)}
                    >
                      忘记密码？
                    </button>
                  </div>
                )}
              </form>
            )}
          </>
        )}
      </div>
      <p className="auth-foot">开源自部署 · 数据保存在你的机器上</p>
      <div className="auth-links">
        <Link href="/privacy">隐私说明</Link>
        <span>·</span>
        <Link href="/terms">使用条款</Link>
      </div>
      <Modal
        open={forgot}
        onOpenChange={setForgot}
        title="重置本地密码"
        description="请在部署服务器上运行以下命令，将用户名替换为你的账号："
      >
        <code className="command-code">
          docker compose exec api app reset-password &lt;用户名&gt;
        </code>
        <p className="muted small mt16">
          多用户部署请联系管理员。重置完成后，用新密码登录。
        </p>
      </Modal>
    </main>
  );
}
