import type { Metadata } from "next";

import { IncidentDetail } from "./IncidentDetail";

export const metadata: Metadata = { title: { absolute: "사건·장애 상세 | 와치냥" } };
export const instant = false;

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <IncidentDetail key={id} number={id} />;
}
