import type { Metadata } from "next";
import { Suspense } from "react";

import { LogsView } from "./LogsView";

export const metadata: Metadata = { title: { absolute: "로그 | 와치냥" } };
export const instant = false;

export default function Page() {
  return (
    <Suspense fallback={null}>
      <LogsView />
    </Suspense>
  );
}
