"use client";

import { ErrorMessage, Modal } from "@/shared/components/ui";
import { LoaderCircle, Upload } from "lucide-react";
import { useRef, useState } from "react";

export function FileUpload({
  upload,
  disabled = false,
  accept,
  maxBytes,
  title,
  inputLabel,
  busyTitle,
  disabledTitle,
  description,
  disabledDescription,
  invalidTypeMessage,
  tooLargeMessage,
  consentKey,
  consentTitle,
  consentDescription,
  consentDetails,
}: {
  upload: (file: File) => Promise<void>;
  disabled?: boolean;
  accept: string;
  maxBytes: number;
  title: string;
  inputLabel: string;
  busyTitle: string;
  disabledTitle: string;
  description: string;
  disabledDescription: string;
  invalidTypeMessage: string;
  tooLargeMessage: string;
  consentKey?: string;
  consentTitle?: string;
  consentDescription?: string;
  consentDetails?: string;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>();
  const [dragging, setDragging] = useState(false);
  const [consent, setConsent] = useState(false);
  const pending = useRef<File | null>(null);
  const input = useRef<HTMLInputElement>(null);
  async function submit(file: File) {
    setBusy(true);
    setError(null);
    try {
      await upload(file);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }
  function choose(file?: File) {
    if (!file || busy || disabled) return;
    if (
      !accept
        .split(",")
        .some((extension) => file.name.toLowerCase().endsWith(extension.trim()))
    ) {
      setError(new Error(invalidTypeMessage));
      return;
    }
    if (file.size > maxBytes) {
      setError(new Error(tooLargeMessage));
      return;
    }
    if (consentKey && !sessionStorage.getItem(consentKey)) {
      pending.current = file;
      setConsent(true);
    } else void submit(file);
  }
  return (
    <div>
      <div
        className={`upload-zone ${disabled ? "disabled" : ""} ${dragging ? "dragging" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          if (!disabled) setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          choose(e.dataTransfer.files[0]);
        }}
      >
        {busy ? (
          <LoaderCircle className="spin" size={28} />
        ) : (
          <Upload size={28} />
        )}
        <b style={{ color: "var(--fg)" }}>
          {busy ? busyTitle : disabled ? disabledTitle : title}
        </b>
        <p className="small">{disabled ? disabledDescription : description}</p>
        <input
          ref={input}
          type="file"
          accept={accept}
          aria-label={inputLabel}
          disabled={busy || disabled}
          onChange={(e) => choose(e.target.files?.[0])}
        />
      </div>
      <div className="mt8">
        <ErrorMessage error={error} />
      </div>
      <Modal
        open={consent}
        onOpenChange={setConsent}
        title={consentTitle || "确认上传"}
        description={consentDescription}
      >
        <p className="muted small">{consentDetails}</p>
        <div className="row end mt24">
          <button
            className="btn btn-outline"
            onClick={() => {
              pending.current = null;
              setConsent(false);
            }}
          >
            取消上传
          </button>
          <button
            className="btn btn-primary"
            onClick={() => {
              if (consentKey) sessionStorage.setItem(consentKey, "1");
              setConsent(false);
              if (pending.current) void submit(pending.current);
              pending.current = null;
            }}
          >
            同意并上传
          </button>
        </div>
      </Modal>
    </div>
  );
}
