import Link from "next/link";
export function NotFoundPage() {
  return (
    <main className="launch-screen">
      <h1>没有找到这个页面</h1>
      <p className="muted">页面可能已被删除，可以从工作台继续。</p>
      <Link className="btn btn-primary" href="/dashboard">
        返回工作台
      </Link>
    </main>
  );
}
