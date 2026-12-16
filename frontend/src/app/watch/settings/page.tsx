import type { Metadata } from "next";

import { SettingsView } from "./SettingsView";

export const metadata: Metadata = { title: { absolute: "설정 | 와치냥" } };
export const instant = false;

export default function Page() {
  return <SettingsView />;
}
