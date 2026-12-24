import type { Metadata } from "next";
import { Suspense } from "react";

import LoginView from "./view";

export const metadata: Metadata = { title: "로그인", robots: { index: false, follow: false } };

export default function Page() {
  return (
    <Suspense fallback={null}>
      <LoginView />
    </Suspense>
  );
}
