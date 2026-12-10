"use client";
import { RouterTable } from "@/components/ops/Favorites";

export default function Page() { return <RouterTable title="Router IP addresses" paths={[["ip/address", "IP addresses"]]} />; }
