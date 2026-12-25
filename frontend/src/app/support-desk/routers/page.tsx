"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";

/** There is no router list in the support desk: send people to the ticket queue instead of a blank 404. */
export default function Page() {
  const r = useRouter();
  useEffect(() => { r.replace("/support-desk"); }, [r]);
  return null;
}
