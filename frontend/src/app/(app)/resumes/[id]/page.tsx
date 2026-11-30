import { ResumeDetailPage } from "@/modules/resumes/pages/ResumeDetailPage";
import { Suspense } from "react";
export default async function Page({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return (
    <Suspense>
      <ResumeDetailPage id={id} />
    </Suspense>
  );
}
