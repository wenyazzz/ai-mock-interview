"use client";
import { FileUpload } from "@/shared/components/FileUpload";
import { uploadResume } from "../api";
import type { Resume } from "../types";

export function UploadDropzone({
  onUploaded,
  disabled = false,
}: {
  onUploaded: (resume: Resume) => void | Promise<void>;
  disabled?: boolean;
}) {
  return (
    <FileUpload
      disabled={disabled}
      accept=".pdf,.docx"
      maxBytes={5 * 1024 * 1024}
      title="上传新简历"
      inputLabel="上传简历"
      busyTitle="正在上传简历…"
      disabledTitle="已保存 5 份简历"
      description="拖拽文件到这里，或点击选择。支持 PDF、DOCX，5 MB 以内。"
      disabledDescription="先删除不再使用的简历，再上传新文件。"
      invalidTypeMessage="只支持 PDF 或 DOCX 文件"
      tooLargeMessage="文件不能超过 5 MB"
      consentKey="resume-consent"
      consentTitle="简历会如何使用"
      consentDescription="上传后将抽取文本，去除姓名和联系方式，再发送给你配置的模型解析为教育、经历和技能。原文件和解析结果保存在本机。"
      consentDetails="你可以先核对、修改解析结果，再用于面试。使用云端模型时，脱敏后的经历会发送到该模型服务。"
      upload={async (file) => {
        await onUploaded(await uploadResume(file));
      }}
    />
  );
}
