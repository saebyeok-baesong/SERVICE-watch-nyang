import type { Metadata } from "next";

import { Home2View } from "./Home2View";

export const metadata: Metadata = { title: { absolute: "홈2 | 와치냥" } };
export const instant = false;

export default function Page() {
  return <Home2View />;
}
