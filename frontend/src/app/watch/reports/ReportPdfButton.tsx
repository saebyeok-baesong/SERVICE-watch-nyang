"use client";

import { isAxiosError } from "axios";
import { Download } from "lucide-react";
import { useState } from "react";

import { readReport } from "../_components/readAccess";
import { docNo } from "../_data";

type ApprovedDocument = { report_no: string; revision_no: number; can_download?: boolean };

export function ReportPdfButton({ report }: { report: ApprovedDocument }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (!report.can_download) return null;
  const number = docNo(report.report_no, report.revision_no);

  async function download() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const file = await readReport<Blob>(`/reports/${encodeURIComponent(report.report_no)}/pdf`, {
        params: { revision_no: report.revision_no },
        responseType: "blob",
      });
      if (file.type !== "application/pdf" || file.size === 0) throw new Error("Invalid PDF");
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
      const status = isAxiosError(cause) ? cause.response?.status : undefined;
      setError(status === 403 ? "이 승인본을 내려받을 권한이 없습니다."
        : status === 401 ? "다시 로그인해 주세요."
        : status === 404 || status === 409 ? "승인본을 확인할 수 없습니다. 목록을 새로고침해 주세요."
        : "PDF를 내려받지 못했습니다. 다시 시도해 주세요.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col items-end gap-1">
      <button type="button" disabled={busy} onClick={download}
        aria-label={`PDF 다운로드 ${number}`}
        className="inline-flex items-center gap-1.5 rounded border border-(--wn-line) bg-white px-3 py-1.5 text-xs font-medium whitespace-nowrap text-(--wn-navy) hover:bg-(--wn-cream) disabled:opacity-60">
        <Download className="size-3.5" aria-hidden />
        {busy ? "PDF 생성 중…" : "PDF 다운로드"}
      </button>
      {error ? <p role="alert" className="text-xs text-(--wn-danger)">{error}</p> : null}
    </div>
  );
}
