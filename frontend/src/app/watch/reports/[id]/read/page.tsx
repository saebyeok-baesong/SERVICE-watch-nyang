import type { Metadata } from "next";

import { ReadView } from "./ReadView";

export const metadata: Metadata = { title: { absolute: "보고서 상세 조회 | 와치냥" } };
export const instant = false;

export default async function Page({ params }: PageProps<"/watch/reports/[id]/read">) {
  const { id } = await params;
  return <ReadView reportId={decodeURIComponent(id)} />;
}
