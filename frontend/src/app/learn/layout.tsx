"use client";
import { BookOpen, GraduationCap, PenTool } from "lucide-react";
import EcosystemShell from "@/components/EcosystemShell";

export default function Layout({ children }: { children: React.ReactNode }) {
  return <EcosystemShell portal="NetPilot Academy" extra={[{ href: "/learn", label: "Courses", icon: GraduationCap }, { href: "/learn?tab=mine", label: "My learning", icon: BookOpen }, { href: "/learn/teach", label: "Teach", icon: PenTool }]}>{children}</EcosystemShell>;
}
