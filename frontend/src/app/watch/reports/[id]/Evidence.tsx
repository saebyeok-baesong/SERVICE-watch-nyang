// 가상 보고서의 근거 식별자를 표시한다.
export function Evidence({ refs }: { refs: string[] }) {
  if (refs.length === 0) return <span className="text-xs text-(--wn-muted)">시스템 값(근거 연결 불필요)</span>;
  return (
    <ul className="flex flex-wrap gap-1">
      {refs.map((ref) => (
        <li key={ref}>
          <span title={ref} className="inline-block rounded-md border border-(--wn-line) bg-(--wn-cream)/60 px-1.5 py-0.5 font-mono text-[11px] text-(--wn-navy)">
            {/^[a-f0-9]{8}-/i.test(ref) ? `${ref.slice(0, 13)}…${ref.slice(-2)}` : ref}
          </span>
        </li>
      ))}
    </ul>
  );
}
