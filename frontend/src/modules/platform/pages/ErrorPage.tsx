"use client";
export function ErrorPage({ reset }: { reset: () => void }) {
  return (
    <main className="launch-screen">
      <h1>页面暂时无法打开</h1>
      <p className="muted">请重新加载后继续。</p>
      <button className="btn btn-primary" onClick={reset}>
        重新加载
      </button>
    </main>
  );
}
