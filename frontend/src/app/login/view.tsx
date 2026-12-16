"use client";

import Image from "next/image";
import { useRouter } from "next/navigation";

import { AuthPanel, GuestOnly, useAuthDialog } from "@/meerkit";

import "../watch/watch.css";

// 로컬 테스트용 로그인 화면. 지금은 로그인하면 무조건 /watch 로 보냅니다.
// TODO: 역할에 따라 수신자는 보고서 열람 화면으로, 나머지는 홈으로 보내야 합니다 (적절한 시기에 분기 추가, 역할 설계 확정 후).
export default function LoginView() {
  const router = useRouter();
  const { openDialog } = useAuthDialog();
  return (
    <GuestOnly redirectTo="/watch">
      <div className="wn-root flex min-h-screen items-center justify-center px-4 py-10">
        <div className="grid w-full max-w-md gap-6">
          <div className="flex items-center gap-4">
            <Image src="/watch/bamnyangi.png" alt="밤냥이" width={72} height={51} priority className="h-auto w-20" />
            <div>
              <p className="text-2xl font-bold leading-none">와치냥</p>
              <p className="mt-1.5 text-sm text-(--wn-muted)">밤새 지켜보고, 아침에 보고서 한 장</p>
            </div>
          </div>
          <div>
            <h1 className="text-[28px] font-extrabold leading-[1.1] tracking-[-0.03em]">로그인</h1>
            <p className="mt-2 text-sm text-(--wn-muted)">아이디와 비밀번호를 입력하세요.</p>
          </div>
          <div className="rounded-2xl border border-(--wn-line) bg-(--wn-card) p-6">
            <AuthPanel
              mode="login"
              onSuccess={() => router.push("/watch")}
              onFindId={() => openDialog("findId")}
              onForgotPassword={() => openDialog("forgot")}
            />
          </div>
        </div>
      </div>
    </GuestOnly>
  );
}
