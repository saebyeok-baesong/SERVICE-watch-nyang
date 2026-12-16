import type { Metadata } from "next";
import { Suspense } from "react";

import { Shell } from "./_components/Shell";

export const metadata: Metadata = {
  title: { default: "와치냥", template: "%s | 와치냥" },
  robots: { index: false, follow: false },
};

export default function WatchLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={null}>
      <Shell>{children}</Shell>
    </Suspense>
  );
}
