import type { Metadata } from "next";

import { ReportView } from "../../_components/ReportView";

export const metadata: Metadata = { title: { absolute: "보고서 상세 조회 | 와치냥" } };
export const instant = false;

export default async function Page({ params }: PageProps<"/watch/reports/[id]/read">) {
  const { id } = await params;
  return <ReportView reportNo={id} readOnly />;
}
