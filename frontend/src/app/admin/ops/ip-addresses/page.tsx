"use client";
import { IpConflicts } from "@/components/network/NetworkCare";
import { RouterTable } from "@/components/ops/Favorites";
import TabbedPage from "@/components/TabbedPage";

export default function Page() {
  return <TabbedPage title="IP addresses" tabs={[
    { value: "addresses", label: "Router addresses", render: () => <RouterTable header={false} title="Router IP addresses" paths={[["ip/address", "IP addresses"], ["ip/dhcp-server/lease", "DHCP leases"], ["ip/arp", "Devices seen (ARP)"]]} /> },
    { value: "conflicts", label: "Conflicts", render: () => <IpConflicts /> }]} />;
}
