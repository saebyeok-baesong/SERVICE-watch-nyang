import type { Metadata } from "next";

import { HomeView } from "./HomeView";

export const metadata: Metadata = { title: { absolute: "홈 | 와치냥" } };
export const instant = false;

export default function Page() {
  return <HomeView />;
}
