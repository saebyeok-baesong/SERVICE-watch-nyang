import type { Metadata } from "next";
import { Suspense } from "react";

import { Operations } from "./Operations";

export const metadata: Metadata = { title: { absolute: "운영 지표 | 와치냥" } };
export const instant = false;

export default function Page() {
  return <Suspense fallback={null}><Operations /></Suspense>;
}
