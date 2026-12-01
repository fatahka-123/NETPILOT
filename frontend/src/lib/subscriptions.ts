/** Which of a customer's subscriptions is their actual service. Unpaid orders and cancelled ones never count. */
const RANK = ["active", "grace", "suspended", "expired", "pending", "pending_installation"];

export function serviceSubscription(list: any[] | undefined, category?: string) {
  return (list ?? [])
    .filter((s) => RANK.includes(s.status) && (!category || !s.package_category || s.package_category === category))
    .sort((a, b) => RANK.indexOf(a.status) - RANK.indexOf(b.status))[0];
}

export const unpaidOrders = (list: any[] | undefined) => (list ?? []).filter((s) => s.status === "awaiting_payment");
