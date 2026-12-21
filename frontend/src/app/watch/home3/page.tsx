import type { Metadata } from "next";

import { Home3View } from "./Home3View";

export const metadata: Metadata = { title: { absolute: "홈3 | 와치냥" } };
export const instant = false;

export default function Home3Page() {
  return <Home3View />;
}
