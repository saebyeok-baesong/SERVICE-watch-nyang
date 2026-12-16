import type { Metadata } from "next";

import { ReviewView } from "./ReviewView";

export const metadata: Metadata = { title: { absolute: "보고서 상세 조회 | 와치냥" } };
export const instant = false;

export default async function Page({ params }: PageProps<"/watch/reports/[id]">) {
  const { id } = await params;
  return <ReviewView reportId={decodeURIComponent(id)} />;
}
