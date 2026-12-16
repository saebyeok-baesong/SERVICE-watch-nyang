import Link from "next/link";

// 근거 칩: 장애 번호는 장애 근거 로그 목록으로, event_id는 해당 로그 상세로 연결
export function Evidence({ refs }: { refs: string[] }) {
  if (refs.length === 0) return <span className="text-xs text-(--wn-muted)">시스템 값(근거 연결 불필요)</span>;
  return (
    <ul className="flex flex-wrap gap-1">
      {refs.map((r) => {
        const href = r.startsWith("INC-") ? `/watch/logs?incident=${r}` : `/watch/logs?event=${r}`;
        return (
          <li key={r}>
            <Link href={href} className="inline-block rounded-md border border-(--wn-line) bg-(--wn-cream)/60 px-1.5 py-0.5 font-mono text-[11px] text-(--wn-navy) hover:bg-(--wn-cream)">
              {r.startsWith("INC-") ? r : `${r.slice(0, 13)}…${r.slice(-2)}`}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
