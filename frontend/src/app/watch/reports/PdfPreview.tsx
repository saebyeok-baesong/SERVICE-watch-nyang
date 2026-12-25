import { ChevronLeft, ChevronRight, Minus, Plus } from "lucide-react";
import type { PDFDocumentProxy, PDFDocumentLoadingTask, RenderTask } from "pdfjs-dist";
import { useEffect, useRef, useState } from "react";

import { ReportDialog } from "./ReportDialog";

const control = "inline-flex items-center gap-1 rounded p-1.5 hover:bg-white disabled:opacity-35";
const error = <p role="alert" className="p-5 text-center text-sm text-(--wn-danger)">미리보기를 표시할 수 없습니다. 창을 닫고 다시 시도해 주세요.</p>;

function PdfPage({ pdf, page, zoom }: { pdf: PDFDocumentProxy; page: number; zoom: number }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [text, setText] = useState<string>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let cancelled = false;
    let render: RenderTask | undefined;
    async function draw() {
      const sheet = await pdf.getPage(page);
      if (cancelled) return;
      const surface = canvas.current!;
      const viewport = sheet.getViewport({ scale: 2.5 });
      surface.width = Math.ceil(viewport.width);
      surface.height = Math.ceil(viewport.height);
      render = sheet.render({ canvas: surface, viewport });
      await render.promise;
      const content = await sheet.getTextContent();
      if (!cancelled) setText(content.items.map(item => "str" in item ? item.str : "").join(" "));
    }
    void draw().catch(() => { if (!cancelled) setFailed(true); });
    return () => { cancelled = true; render?.cancel(); };
  }, [pdf, page]);

  if (failed) return error;
  return (
    <div className="min-h-0 flex-1 overflow-auto overscroll-contain bg-[#e9eaf0] p-2 sm:p-4">
      {text === undefined && <p role="status" className="text-center text-sm">페이지를 불러오고 있습니다.</p>}
      <canvas ref={canvas} style={{ width: `${zoom}%`, maxWidth: 8 * zoom }}
        className="mx-auto bg-white shadow-sm" aria-hidden />
      <p className="sr-only">{text}</p>
    </div>
  );
}

export function PdfPreview({ file, number, close }: { file: Blob; number: string; close: () => void }) {
  const [pdf, setPdf] = useState<PDFDocumentProxy>();
  const [failed, setFailed] = useState(false);
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState(100);

  useEffect(() => {
    let cancelled = false;
    let task: PDFDocumentLoadingTask | undefined;
    async function load() {
      const [viewer, data] = await Promise.all([import("pdfjs-dist"), file.arrayBuffer()]);
      if (cancelled) return;
      viewer.GlobalWorkerOptions.workerSrc = new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url).href;
      task = viewer.getDocument({ data });
      const document = await task.promise;
      if (!cancelled) setPdf(document);
    }
    void load().catch(() => { if (!cancelled) setFailed(true); });
    return () => { cancelled = true; void task?.destroy(); };
  }, [file]);

  return (
    <ReportDialog title={`승인본 미리보기 · ${number}`} close={close}>
      <div className="flex h-[min(78dvh,calc(90dvh_-_5rem))] flex-col">
        {failed ? error : !pdf ? <p role="status" className="p-5 text-center text-sm">승인본을 불러오고 있습니다.</p> : <>
          <div className="flex flex-wrap items-center justify-center gap-x-3 bg-(--wn-paper) py-1 text-sm text-(--wn-navy) sm:gap-x-6">
            <div className="flex items-center gap-2">
              <button type="button" className={control} disabled={page === 1} onClick={() => setPage(page - 1)}>
                <ChevronLeft className="size-4" aria-hidden />이전
              </button>
              <span aria-live="polite" className="tabular-nums">{page} / {pdf.numPages}쪽</span>
              <button type="button" className={control} disabled={page === pdf.numPages} onClick={() => setPage(page + 1)}>
                다음<ChevronRight className="size-4" aria-hidden />
              </button>
            </div>
            <div className="flex items-center gap-1">
              <button type="button" className={control} aria-label="축소" disabled={zoom <= 75} onClick={() => setZoom(zoom - 25)}><Minus className="size-4" /></button>
              <span className="min-w-11 text-center tabular-nums">{zoom}%</span>
              <button type="button" className={control} aria-label="확대" disabled={zoom >= 200} onClick={() => setZoom(zoom + 25)}><Plus className="size-4" /></button>
            </div>
          </div>
          <PdfPage key={page} pdf={pdf} page={page} zoom={zoom} />
        </>}
      </div>
    </ReportDialog>
  );
}
