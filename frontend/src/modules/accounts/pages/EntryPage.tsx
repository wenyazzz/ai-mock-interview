"use client";
import { getMe, getSetupStatus } from "@/modules/accounts/api";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
export function EntryPage() {
  const router = useRouter();
  useEffect(() => {
    let disposed = false;
    getSetupStatus()
      .then(async (setup) => {
        let route = "/setup";
        if (setup.account_exists) {
          route = await getMe()
            .then(() => (setup.setup_completed ? "/dashboard" : "/setup"))
            .catch(() => "/login");
        }
        if (!disposed) router.replace(route);
      })
      .catch(() => {
        if (!disposed) router.replace("/login");
      });
    return () => {
      disposed = true;
    };
  }, [router]);
  return (
    <main className="launch-screen">
      <span className="brand-mark">AI</span>
      <p>正在打开模拟面试…</p>
    </main>
  );
}
