import { redirect } from "next/navigation";

export default function IntelRedirectPage() {
  redirect("/agent?mode=intel");
}
