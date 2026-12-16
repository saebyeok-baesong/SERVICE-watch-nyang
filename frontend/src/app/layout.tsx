import type { Metadata, Viewport } from "next";

import { MeerkitProvider, meerkitConfig, themeInitScript } from "@/meerkit";

import "./globals.css";

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000";
const TITLE = "Watch냥 — 밤새 지켜보고, 아침에 보고서 한 장으로 말합니다";
const DESCRIPTION = "보안·장애 로그를 밤새 지켜보고, 아침에 검토·승인할 보고서 초안으로 정리해 주는 서비스입니다.";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: { default: TITLE, template: "%s | 와치냥" },
  description: DESCRIPTION,
  applicationName: "Watch냥",
  alternates: { canonical: "/" },
  openGraph: { type: "website", locale: "ko_KR", siteName: "Watch냥", url: "/", title: TITLE, description: DESCRIPTION },
  twitter: { card: "summary_large_image", title: TITLE, description: DESCRIPTION },
  formatDetection: { telephone: false, email: false, address: false },
};

export const viewport: Viewport = { themeColor: "#F6F6F3", colorScheme: "light" };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="ko" suppressHydrationWarning data-mk-theme={meerkitConfig.theme} data-mk-motion={meerkitConfig.motion ? "on" : "off"}>
      <head>
        {/* 첫 화면이 그려지기 전에 저장된 테마를 적용해서 새로고침 때 깜빡이지 않게 한다 */}
        <script dangerouslySetInnerHTML={{ __html: themeInitScript }} />
        <link
          rel="stylesheet"
          href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css"
        />
      </head>
      <body>
        <MeerkitProvider>{children}</MeerkitProvider>
      </body>
    </html>
  );
}
