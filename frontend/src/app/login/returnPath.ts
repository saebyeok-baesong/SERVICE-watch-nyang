const HOME = "/watch";

export function loginHref({ pathname, search, hash }: Pick<Location, "pathname" | "search" | "hash">) {
  const returnTo = pathname + search + hash;
  return returnTo === HOME ? "/login" : `/login?${new URLSearchParams({ returnTo })}`;
}

export function watchReturnPath(returnTo: string | null) {
  if (!returnTo?.startsWith(HOME)) return HOME;

  // 상대 경로를 정규화한 뒤에도 와치냥 안에 있어야 한다. 기준 주소는 파싱에만 쓴다.
  const { pathname, search, hash } = new URL(returnTo, "https://watchnyang.invalid");
  if (pathname !== HOME && !pathname.startsWith(`${HOME}/`)) return HOME;
  return pathname + search + hash;
}
