"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { AlertCircle, Check, FileText, LoaderCircle, X } from "lucide-react";
import type { ReactNode } from "react";

export function Loading({ text = "正在加载…" }: { text?: string }) {
  return (
    <div className="data-loading" role="status">
      <LoaderCircle className="spin" size={20} />
      <span>{text}</span>
    </div>
  );
}

export function ErrorMessage({
  error,
  retry,
}: {
  error?: unknown;
  retry?: () => void;
}) {
  if (!error) return null;
  const message = error instanceof Error ? error.message : String(error);
  const requestId =
    error && typeof error === "object" && "requestId" in error
      ? error.requestId
      : undefined;
  return (
    <div className="alert alert-danger" role="alert">
      <AlertCircle size={18} />
      <div className="grow">
        {message}
        {typeof requestId === "string" && (
          <p className="hint mt4">请求编号：{requestId}</p>
        )}
      </div>
      {retry && (
        <button className="btn btn-outline btn-sm" onClick={retry}>
          重试
        </button>
      )}
    </div>
  );
}

export function Empty({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty-state">
      <FileText size={32} />
      <h2>{title}</h2>
      {description && <p className="muted">{description}</p>}
      {children && <div className="mt16">{children}</div>}
    </div>
  );
}

export function Modal({
  open,
  onOpenChange,
  title,
  description,
  children,
  wide = false,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  children: ReactNode;
  wide?: boolean;
}) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content
          className={`dialog-content ${wide ? "dialog-wide" : ""}`}
        >
          <div className="row between mb12">
            <Dialog.Title className="dialog-title">{title}</Dialog.Title>
            <Dialog.Close
              className="btn btn-ghost btn-icon"
              aria-label="关闭弹窗"
            >
              <X size={18} />
            </Dialog.Close>
          </div>
          <Dialog.Description
            className={description ? "muted mb16" : "sr-only"}
          >
            {description || title}
          </Dialog.Description>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export function ConfirmModal({
  open,
  onOpenChange,
  title,
  description,
  confirmText,
  onConfirm,
  busy,
  error,
  children,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  confirmText: string;
  onConfirm: () => void;
  busy?: boolean;
  error?: unknown;
  children?: ReactNode;
}) {
  return (
    <Modal
      open={open}
      onOpenChange={onOpenChange}
      title={title}
      description={description}
    >
      {children}
      <ErrorMessage error={error} />
      <div className="row end mt24">
        <button
          className="btn btn-outline"
          onClick={() => onOpenChange(false)}
          disabled={busy}
        >
          取消
        </button>
        <button className="btn btn-danger" onClick={onConfirm} disabled={busy}>
          {busy && <LoaderCircle className="spin" size={16} />}
          {confirmText}
        </button>
      </div>
    </Modal>
  );
}

export function Segments<T extends string | number>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
  label: string;
}) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map((option) => (
        <button
          type="button"
          key={option.value}
          aria-pressed={value === option.value}
          className={value === option.value ? "on" : ""}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

export function Toggle({
  value,
  onChange,
  label,
  disabled,
}: {
  value: boolean;
  onChange: (value: boolean) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={value}
      aria-label={label}
      disabled={disabled}
      className={`switch ${value ? "on" : ""}`}
      onClick={() => onChange(!value)}
    />
  );
}

export function OptionCard({
  selected,
  onClick,
  title,
  children,
  disabled,
}: {
  selected: boolean;
  onClick: () => void;
  title: ReactNode;
  children?: ReactNode;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      className={`opt ${selected ? "on" : ""}`}
      onClick={onClick}
      aria-pressed={selected}
      disabled={disabled}
    >
      <span className="tick">{selected && <Check size={12} />}</span>
      <div className="opt-title">{title}</div>
      {children && <div className="opt-desc">{children}</div>}
    </button>
  );
}

export function TagEditor({
  value,
  onChange,
  label = "关键技能",
}: {
  value: string[];
  onChange: (value: string[]) => void;
  label?: string;
}) {
  return (
    <div className="field">
      <label className="label">{label}</label>
      <div className="row wrap">
        {value.map((tag, index) => (
          <span className="tag" key={`${tag}-${index}`}>
            {tag}
            <button
              type="button"
              className="tag-remove"
              aria-label={`删除 ${tag}`}
              onClick={() => onChange(value.filter((_, i) => i !== index))}
            >
              <X size={13} />
            </button>
          </span>
        ))}
      </div>
      <input
        className="input"
        placeholder="输入技能，按 Enter 添加"
        aria-label={`添加${label}`}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            const next = event.currentTarget.value.trim();
            if (next && !value.includes(next)) onChange([...value, next]);
            event.currentTarget.value = "";
          }
        }}
      />
    </div>
  );
}
