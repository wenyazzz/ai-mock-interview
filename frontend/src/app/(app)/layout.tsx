import { AppShell } from "@/layouts/AppShell";
import "@/shared/assets/pages.css";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return <AppShell>{children}</AppShell>;
}
