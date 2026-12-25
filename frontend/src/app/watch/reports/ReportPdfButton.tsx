"use client";

import { isAxiosError } from "axios";
import { Download, Eye } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { readReport } from "../_components/readAccess";
import { docNo } from "../_data";
import { PdfPreview } from "./PdfPreview";

type ApprovedDocument = { report_no: string; revision_no: number; can_download?: boolean };

const button = "inline-flex items-center gap-1.5 rounded border border-(--wn-line) bg-white px-3 py-1.5 text-xs font-medium whitespace-nowrap text-(--wn-navy) hover:bg-(--wn-cream) disabled:opacity-60";

export function ReportPdfButton({ report }: { report: ApprovedDocument }) {
  const [busy, setBusy] = useState<"preview" | "download" | null>(null);
  const [preview, setPreview] = useState<Blob | null>(null);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  if (!report.can_download) return null;
  const number = docNo(report.report_no, report.revision_no);

  async function openPdf(action: "preview" | "download") {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setBusy(action);
    setError("");
    try {
      const file = await readReport<Blob>(`/reports/${encodeURIComponent(report.report_no)}/pdf`, {
        params: { revision_no: report.revision_no, preview: action === "preview" ? true : undefined },
        responseType: "blob",
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      if (file.type !== "application/pdf" || file.size === 0) throw new Error("Invalid PDF");
      if (action === "preview") {
        setPreview(file);
        return;
      }
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${number}.pdf`;
      document.body.appendChild(link);
      try {
        link.click();
      } finally {
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
      }
    } catch (cause) {
      if (controller.signal.aborted) return;
      const status = isAxiosError(cause) ? cause.response?.status : undefined;
      setError(status === 403 ? "이 승인본의 PDF를 볼 권한이 없습니다."
        : status === 401 ? "다시 로그인해 주세요."
        : status === 404 || status === 409 ? "승인본을 확인할 수 없습니다. 목록을 새로고침해 주세요."
        : action === "preview" ? "미리보기를 불러오지 못했습니다. 다시 시도해 주세요."
        : "PDF를 내려받지 못했습니다. 다시 시도해 주세요.");
    } finally {
      request.current = null;
      setBusy(null);
    }
  }

  return (
    <div className="flex flex-col items-end gap-1">
      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={!!busy} onClick={() => openPdf("preview")}
          aria-label={`미리보기 ${number}`} aria-haspopup="dialog" className={button}>
          <Eye className="size-3.5" aria-hidden />
          {busy === "preview" ? "불러오는 중…" : "미리보기"}
        </button>
        <button type="button" disabled={!!busy} onClick={() => openPdf("download")}
          aria-label={`PDF 다운로드 ${number}`} className={button}>
          <Download className="size-3.5" aria-hidden />
          {busy === "download" ? "PDF 생성 중…" : "PDF 다운로드"}
        </button>
      </div>
      {error ? <p role="alert" className="text-xs text-(--wn-danger)">{error}</p> : null}
      {preview && <PdfPreview file={preview} number={number} close={() => setPreview(null)} />}
    </div>
  );
}
