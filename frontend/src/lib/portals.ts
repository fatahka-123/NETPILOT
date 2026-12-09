/** Who may open each portal — one list used by the portal shells and by sign-in, so nobody lands in another portal. */
import { STAFF_ROLES, matches, type User } from "./auth";

export const CUSTOMER_ROLES = ["residential_customer", "hotspot_customer", "business_customer", "institutional_customer"];

const RULES: [string, string, (u: User, can: (c: string) => boolean) => boolean][] = [
  ["/admin", "Admin Command Centre", (u) => STAFF_ROLES.includes(u.role)],
  ["/noc", "Network Operations Centre", (_, can) => can("network.view")],
  ["/support-desk", "Support & Field Operations", (_, can) => can("support.view") || can("fieldops.view")],
  ["/tech", "Technician portal", (_, can) => can("fieldops.view")],
  ["/partner-portal", "Partner & reseller portal", (_, can) => can("partners.portal") || can("hotspot.partner")],
  ["/business", "NetPilot Business", (u) => u.role === "business_customer"],
  ["/portal", "Customer portal", (u) => CUSTOMER_ROLES.includes(u.role)],
];

export function portalFor(path: string) {
  const r = RULES.find(([prefix]) => path === prefix || path.startsWith(prefix + "/"));
  return r ? { prefix: r[0], name: r[1], check: r[2] } : null;
}

/** Can this account open this path? Paths outside the portals are always fine. */
export function canOpen(path: string, user: User | null): boolean {
  const p = portalFor(path);
  if (!p) return true;
  if (!user) return false;
  return p.check(user, (code) => matches(user.permissions, code));
}

/** Where "My account" lives for this person: inside their own portal, so their side panel stays. */
export const ACCOUNT_AREAS = ["/admin", "/noc", "/support-desk", "/tech", "/partner-portal", "/business", "/portal"];
export function accountHref(path: string, tab?: string) {
  const area = ACCOUNT_AREAS.find((a) => path === a || path.startsWith(a + "/"));
  return `${area ? `${area}/account` : "/account"}${tab ? `?tab=${tab}` : ""}`;
}
