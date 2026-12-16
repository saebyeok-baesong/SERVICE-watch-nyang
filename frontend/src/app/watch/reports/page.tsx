import type { Metadata } from "next";

import { ReportsView } from "./ReportsView";

export const metadata: Metadata = { title: { absolute: "보고서 | 와치냥" } };
export const instant = false;

export default function Page() {
  return <ReportsView />;
}
