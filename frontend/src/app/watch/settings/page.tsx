import type { Metadata } from "next";
import { Suspense } from "react";

import { SettingsView } from "./SettingsView";

export const metadata: Metadata = { title: { absolute: "설정 | 와치냥" } };
export const instant = false;

export default function Page() {
  return <Suspense fallback={<p role="status">설정을 불러오고 있습니다.</p>}><SettingsView /></Suspense>;
}
