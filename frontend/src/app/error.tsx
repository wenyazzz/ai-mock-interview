"use client";
import { ErrorPage } from "@/modules/platform/pages/ErrorPage";
export default function ErrorBoundary({ reset }: { reset: () => void }) {
  return <ErrorPage reset={reset} />;
}
