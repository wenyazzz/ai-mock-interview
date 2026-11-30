"use client";

export function JobDescription({ text }: { text: string | undefined }) {
  if (!text) return null;
  return (
    <details className="card card-pad mt16" open>
      <summary className="link-btn">完整岗位 JD</summary>
      <p
        className="small muted mt12"
        style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}
      >
        {text}
      </p>
    </details>
  );
}
