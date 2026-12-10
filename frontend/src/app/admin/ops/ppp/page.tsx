"use client";
import { RouterTable } from "@/components/ops/Favorites";

export default function Page() { return <RouterTable title="Router PPP (PPPoE)" paths={[["ppp/secret", "PPPoE logins"], ["ppp/active", "Online now"], ["ppp/profile", "Profiles"]]} />; }
