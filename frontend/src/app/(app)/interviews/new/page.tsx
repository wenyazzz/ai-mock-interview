"use client";
import { InterviewWizard } from "@/modules/interviews/pages/InterviewWizard";
import { ResumeChoice } from "@/modules/resumes/components/ResumeChoice";
import { UploadDropzone } from "@/modules/resumes/components/UploadDropzone";
import { Suspense } from "react";
export default function Page() {
  return (
    <Suspense>
      <InterviewWizard
        ResumeUploader={UploadDropzone}
        ResumeChoice={ResumeChoice}
      />
    </Suspense>
  );
}
