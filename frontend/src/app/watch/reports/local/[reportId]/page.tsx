import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { mockHomeReport } from "../../../homeMockData";
import { LocalReportView } from "./LocalReportView";

export const metadata: Metadata = { title: { absolute: "보고서 상세 조회 | 와치냥" } };
export const instant = false;

export default async function Page({ params, searchParams }: {
  params: Promise<{ reportId: string }>;
  searchParams: Promise<{ sample?: string | string[] }>;
}) {
  const { reportId } = await params;
  const { sample } = await searchParams;
  const mock = sample === "1";
  if (mock && !mockHomeReport(reportId)) notFound();
  return <LocalReportView reportNo={reportId} mock={mock} />;
}
