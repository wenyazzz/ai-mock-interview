import { ReportPage } from "@/modules/reports/pages/ReportPage";
export default async function Page({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <ReportPage id={id} />;
}
