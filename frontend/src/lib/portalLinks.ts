import { usePathname } from "next/navigation";

/**
 * The Network Operations pages are also shown inside the admin portal (Network overview, alerts, router pages…).
 * Their links must keep an admin user in the admin portal: a link to /noc/... would quietly switch the side panel
 * to the Network Operations portal, where "Dashboard" is replaced by "Network overview".
 */
export function adminEquivalent(path: string): string {
  if (path === "/noc") return "/admin/network";
  if (path === "/noc/alerts") return "/admin/devices/alerts";
  if (path === "/noc/health") return "/admin/network-health";
  if (path === "/noc/routers") return "/admin/ops/routers";
  if (path === "/noc/starlink") return "/admin/devices/starlink";
  if (path === "/noc/access-points") return "/admin/devices/access-points";
  if (path === "/noc/topology") return "/admin/devices/map";
  if (path === "/noc/incidents") return "/admin/ops/incidents";
  if (path === "/noc/load-balance") return "/admin/ops/load-balance";
  const router = path.match(/^\/noc\/routers\/(\d+)$/);
  if (router) return `/admin/hotspot/routers/${router[1]}`;
  return path;
}

/** Link builder for shared Network Operations pages: stays in whichever portal the page is open in. */
export function useNocHref() {
  const inAdmin = (usePathname() || "").startsWith("/admin");
  return (path: string) => (inAdmin ? adminEquivalent(path) : path);
}
