import { AuthPage } from "@/modules/accounts/pages/AuthPage";
import { Suspense } from "react";
export default function Page() {
  return (
    <Suspense>
      <AuthPage />
    </Suspense>
  );
}
