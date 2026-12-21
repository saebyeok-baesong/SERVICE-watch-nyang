"use client";

import { useId, useState, type ReactNode } from "react";

// 화면 확인용 도구 줄(미리 보기 역할 등)을 아코디언처럼 접었다 펴는 래퍼.
// 화면이 완성되면 사라질 부분이므로, 접어서 다른 컴포넌트의 실제 위치를 확인하는 용도로만 쓴다.
export function PreviewBar({ label = "미리 보기 역할", className = "mb-4", children }: { label?: string; className?: string; children: ReactNode }) {
  const [open, setOpen] = useState(true);
  const panelId = useId();

  return (
    <div className={`${className} text-xs text-(--wn-muted)`}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((v) => !v)}
        className="inline-flex items-center gap-1 rounded px-1 py-0.5 font-medium hover:text-(--wn-ink)"
      >
        <span aria-hidden className={`inline-block transition-transform ${open ? "" : "-rotate-90"}`}>▾</span>
        {label}
        <span className="font-normal">{open ? "접기" : "펼치기"}</span>
      </button>
      <div id={panelId} className={`${open ? "flex" : "hidden"} mt-2 flex-wrap items-center gap-2`}>
        {children}
      </div>
    </div>
  );
}
