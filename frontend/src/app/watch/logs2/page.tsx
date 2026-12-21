import { notFound, redirect } from "next/navigation";
import { Suspense } from "react";

import { localLogsHref } from "../logs/paths";

export const instant = false;

type Logs2SearchParams = PageProps<"/watch/logs2">["searchParams"];

async function RedirectToLogs({ searchParams }: { searchParams: Logs2SearchParams }): Promise<never> {
  const { incident } = await searchParams;
  redirect(localLogsHref(typeof incident === "string" ? incident : undefined));
}

export default function Page({ searchParams }: PageProps<"/watch/logs2">) {
  if (process.env.NODE_ENV !== "development") notFound();

  return (
    <Suspense fallback={null}>
      <RedirectToLogs searchParams={searchParams} />
    </Suspense>
  );
}
