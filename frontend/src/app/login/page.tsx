import type { Metadata } from "next";

import LoginView from "./view";

export const metadata: Metadata = { title: "로그인", robots: { index: false, follow: false } };

export default function Page() {
  return <LoginView />;
}
