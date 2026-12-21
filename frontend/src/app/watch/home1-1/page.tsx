import type { Metadata } from "next";

import { Home11View } from "./Home11View";

export const metadata: Metadata = { title: { absolute: "홈1-1 | 와치냥" } };
export const instant = false;

export default function Page() {
  return <Home11View />;
}
