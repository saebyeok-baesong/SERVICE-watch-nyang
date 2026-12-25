"use client";

import { Card } from "../_components/Shell";
import { kst } from "./Panels";
import { button, opsError, useOps } from "./useOps";

type Span = { span_id: string; parent_span_id: string | null; service: string; kind: string; start: string; duration_ms: number; status: string };

export function Trace({ id, close }: { id: string; close: () => void }) {
  const query = useOps<{ spans: Span[] }>("traces/" + encodeURIComponent(id));
  return <Card className="mt-4">
    <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
      <h3 className="font-semibold">요청 흐름 <span className="font-mono text-xs break-all">{id}</span></h3>
      <button className={button} onClick={close}>닫기</button>
    </div>
    {query.isError ? <p role="alert">{opsError(query.error)}</p> : query.isPending ? <p role="status">요청 흐름 조회 중</p> :
      <ol className="divide-y divide-(--wn-line) text-sm">
        {query.data.spans.map(s => <li key={s.span_id} className="flex flex-wrap gap-3 py-3">
          <time>{kst(s.start)}</time><strong>{s.service} · {s.kind}</strong>
          <span>{s.duration_ms} ms</span><span className={s.status === "error" ? "text-(--wn-danger)" : ""}>{s.status}</span>
          <span className="font-mono text-xs text-(--wn-muted)">{s.parent_span_id ? s.parent_span_id + " → " : ""}{s.span_id}</span>
        </li>)}
      </ol>}
  </Card>;
}
