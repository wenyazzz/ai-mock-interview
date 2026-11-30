import { Room } from "@/modules/interviews/pages/Room";
export default async function RoomPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <Room id={id} />;
}
