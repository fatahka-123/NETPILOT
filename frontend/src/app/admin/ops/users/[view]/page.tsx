"use client";
import { useParams } from "next/navigation";
import { UsersList } from "@/components/ops/Selling";

export default function Page() { const { view } = useParams<{ view: string }>(); return <UsersList key={view} view={view} />; }
