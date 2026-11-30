"use client";
import { AuthPage } from "@/modules/accounts/pages/AuthPage";
import { ModelForm } from "@/modules/model_config/components/ModelForm";
import { Suspense } from "react";
export default function Page() {
  return (
    <Suspense>
      <AuthPage setup ModelSetupForm={ModelForm} />
    </Suspense>
  );
}
