import { X } from "lucide-react";
import { useLayoutEffect, useRef, type ReactNode } from "react";

export function ReportDialog({ title, close, children }: {
  title: string;
  close: () => void;
  children: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const node = dialog.current!;
    node.showModal();
    return () => node.close();
  }, []);

  return (
    <dialog ref={dialog} aria-label={title} onCancel={event => { event.preventDefault(); close(); }}
      className="wn-card-surface m-auto max-h-[90dvh] w-[min(62rem,95vw)] overflow-hidden border border-(--wn-line) bg-white text-(--wn-ink) shadow-xl backdrop:bg-black/40 open:flex open:flex-col">
      <header className="flex shrink-0 items-center justify-between gap-3 border-b border-(--wn-line) px-4 py-3 sm:px-6">
        <h2 className="min-w-0 text-base font-semibold wrap-anywhere">{title}</h2>
        <button type="button" onClick={close} className="inline-flex shrink-0 items-center gap-1 rounded px-2 py-1 text-sm text-(--wn-navy) hover:bg-(--wn-paper)">
          <X className="size-4" aria-hidden />닫기
        </button>
      </header>
      <div className="min-h-0 overflow-y-auto overscroll-contain">{children}</div>
    </dialog>
  );
}
