"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";

/** The hotspot area moved to its own section: Admin → Public hotspot. */
export default function Moved() {
  const r = useRouter();
  useEffect(() => { r.replace("/admin/hotspot"); }, [r]);
  return null;
}
