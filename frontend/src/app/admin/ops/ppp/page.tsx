"use client";
import { Reconnects } from "@/components/network/NetworkCare";
import { RouterTable } from "@/components/ops/Favorites";
import TabbedPage from "@/components/TabbedPage";

export default function Page() {
  return <TabbedPage title="PPP (PPPoE)" tabs={[
    { value: "router", label: "On the router", render: () => <RouterTable header={false} title="Router PPP (PPPoE)" paths={[["ppp/secret", "PPPoE logins"], ["ppp/active", "Online now"], ["ppp/profile", "Profiles"]]} /> },
    { value: "reconnects", label: "Reconnecting customers", render: () => <Reconnects /> }]} />;
}
