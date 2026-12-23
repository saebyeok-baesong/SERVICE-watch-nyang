import type { Metadata } from "next";
import { Suspense } from "react";

import { LocalSecurityLogsView } from "./LocalSecurityLogs";

export const metadata: Metadata = { title: { absolute: "로그 | 와치냥" } };
export const instant = false;

export default function Page() {
  return (
    <Suspense fallback={null}>
      <LocalSecurityLogsView />
    </Suspense>
  );
}
