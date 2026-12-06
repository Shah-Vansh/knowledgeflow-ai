import { redirect } from "next/navigation";

// "Quick answer" was merged into Chat (which can now also be limited to chosen documents).
// Old links and bookmarks to /query land on Chat.
export default function QueryRedirect() {
  redirect("/chat");
}
