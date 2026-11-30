"use client";
import { createPosition, updatePosition } from "@/modules/positions/api";

import { listPositions } from "@/modules/positions/api";

import type { Position } from "@/modules/positions/types";
import {
  ErrorMessage,
  Loading,
  Modal,
  TagEditor,
  Toggle,
} from "@/shared/components/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Edit3, Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

type PositionForm = {
  name: string;
  category: "前端" | "后端" | "Agent" | "算法" | "具身智能" | "其他";
  description: string;
  skills: string[];
  default_jd: string;
  enabled: boolean;
};
const blank: PositionForm = {
  name: "",
  category: "其他",
  description: "",
  skills: [],
  default_jd: "",
  enabled: true,
};

export function PositionsPanel() {
  const client = useQueryClient();
  const positions = useQuery({
    queryKey: ["positions", "all"],
    queryFn: () => listPositions({ include_disabled: true }),
  });
  const [editing, setEditing] = useState<string | null | undefined>();
  const [form, setForm] = useState<PositionForm>(blank);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  async function refresh() {
    await client.invalidateQueries({ queryKey: ["positions"] });
  }
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (!form.name.trim()) throw new Error("请填写岗位名称。");
      if (!form.description.trim()) throw new Error("请填写考察重点说明。");
      await (editing ? updatePosition(editing, form) : createPosition(form));
      await refresh();
      setEditing(undefined);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }
  async function toggle(position: Position, enabled: boolean) {
    setError(null);
    try {
      await updatePosition(position.id, { enabled });
      await refresh();
    } catch (e) {
      setError(e);
    }
  }
  return (
    <>
      <div className="row between mb16">
        <h2>岗位与题库</h2>
        <button
          className="btn btn-primary btn-sm"
          onClick={() => {
            setForm(blank);
            setEditing(null);
            setError(null);
          }}
        >
          <Plus size={14} />
          新增岗位
        </button>
      </div>
      <p className="small muted mb16">
        内置模板可以编辑和停用，升级不会覆盖你的修改。新建面试时可选用知识资料和已审核的题目。
      </p>
      <ErrorMessage error={error || positions.error} />
      {positions.isPending ? (
        <Loading />
      ) : (
        <section className="card">
          {positions.data?.items.map((position) => (
            <div className="model-row" key={position.id}>
              <div className="row between">
                <div className="grow">
                  <div className="row">
                    <b>{position.name}</b>
                    <span className="badge badge-outline">
                      {position.category}
                    </span>
                    {position.builtin && <span className="badge">内置</span>}
                  </div>
                  <p className="small muted mt8">{position.description}</p>
                  <div className="skill-tags mt8">
                    {position.skills.map((skill) => (
                      <span className="tag small" key={skill}>
                        {skill}
                      </span>
                    ))}
                  </div>
                </div>
                <div className="row g12">
                  <button
                    className="btn btn-ghost btn-icon"
                    aria-label={`编辑 ${position.name}`}
                    onClick={() => {
                      setForm({
                        name: position.name,
                        category: position.category as PositionForm["category"],
                        description: position.description,
                        skills: position.skills,
                        default_jd: position.default_jd,
                        enabled: position.enabled,
                      });
                      setEditing(position.id);
                      setError(null);
                    }}
                  >
                    <Edit3 size={16} />
                  </button>
                  <Toggle
                    label={`启用 ${position.name}`}
                    value={position.enabled}
                    onChange={(enabled) => toggle(position, enabled)}
                  />
                </div>
              </div>
            </div>
          ))}
        </section>
      )}
      <section className="card card-pad mt24">
        <h3>参考题目（可选）</h3>
        <p className="muted small mt8">
          在知识库中上传资料、生成或编写题目，核对参考答案和评分标准后启用。
        </p>
        <Link className="btn btn-outline btn-sm mt12" href="/knowledge">
          管理知识库与题库
        </Link>
      </section>
      <Modal
        open={editing !== undefined}
        onOpenChange={(open) => !open && setEditing(undefined)}
        title={editing ? "编辑岗位模板" : "新增岗位模板"}
        description="考察重点会作为出题参考，不提前固定用户将遇到的问题。"
        wide
      >
        <form onSubmit={save}>
          <div className="grid2">
            <div className="field">
              <label className="label" htmlFor="position-name">
                岗位名称
              </label>
              <input
                id="position-name"
                className="input"
                value={form.name}
                onChange={(e) =>
                  setForm((v) => ({ ...v, name: e.target.value }))
                }
              />
            </div>
            <div className="field">
              <label className="label" htmlFor="position-category">
                方向
              </label>
              <select
                id="position-category"
                className="select"
                value={form.category}
                onChange={(e) =>
                  setForm((v) => ({
                    ...v,
                    category: e.target.value as PositionForm["category"],
                  }))
                }
              >
                {["前端", "后端", "Agent", "算法", "具身智能", "其他"].map(
                  (value) => (
                    <option key={value}>{value}</option>
                  ),
                )}
              </select>
            </div>
          </div>
          <div className="field">
            <label className="label" htmlFor="position-description">
              考察重点
            </label>
            <textarea
              id="position-description"
              className="textarea"
              rows={3}
              value={form.description}
              onChange={(e) =>
                setForm((v) => ({ ...v, description: e.target.value }))
              }
            />
          </div>
          <TagEditor
            value={form.skills}
            onChange={(skills) => setForm((v) => ({ ...v, skills }))}
          />
          <div className="field">
            <label className="label" htmlFor="position-jd">
              岗位 JD 模板
            </label>
            <textarea
              id="position-jd"
              className="textarea"
              rows={7}
              maxLength={5000}
              value={form.default_jd}
              onChange={(e) =>
                setForm((v) => ({ ...v, default_jd: e.target.value }))
              }
            />
          </div>
          <ErrorMessage error={error} />
          <div className="row end">
            <button className="btn btn-primary" disabled={busy}>
              保存岗位模板
            </button>
          </div>
        </form>
      </Modal>
    </>
  );
}
