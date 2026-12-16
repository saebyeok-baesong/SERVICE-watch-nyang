import { redirect } from "next/navigation";

// 와치냥은 /watch 가 첫 화면입니다.
export default function Home() {
  redirect("/watch");
}
