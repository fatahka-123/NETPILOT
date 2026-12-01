"use client";
import { ShoppingCart } from "lucide-react";
import { useState } from "react";
import PaymentFlow from "@/components/PaymentFlow";
import { Alert, Button, Modal, useToast } from "@/components/ui";
import { post } from "@/lib/api";
import { kes } from "@/lib/format";
import { unpaidOrders } from "@/lib/subscriptions";

/** Packages the customer chose but hasn't paid for. They are orders, not service: pay to continue, or cancel. */
export default function UnpaidOrders({ subs, onChange }: { subs: any[] | undefined; onChange: () => void }) {
  const toast = useToast();
  const [paying, setPaying] = useState<any>(null);
  const orders = unpaidOrders(subs);
  if (!orders.length) return null;
  return (
    <>
      {orders.map((o) => (
        <Alert key={o.id} tone="warning">
          <span className="flex items-center gap-2 font-semibold"><ShoppingCart className="h-4 w-4" />Unpaid order: {o.package_name}</span>
          <span className="block text-sm">The payment for this package didn't go through, so nothing was charged and nothing has been set up yet. Pay to continue, or cancel the order. Unpaid orders are cancelled automatically after 24 hours.</span>
          <div className="mt-2 flex flex-wrap gap-2">
            <Button size="sm" onClick={() => setPaying(o)}>Pay {kes(o.package_price)}</Button>
            <Button size="sm" variant="ghost" onClick={async () => {
              try { await post(`/subscriptions/subscriptions/${o.id}/cancel_order/`); toast("Order cancelled. Nothing was charged."); onChange(); }
              catch (e: any) { toast(e.message, "error"); }
            }}>Cancel order</Button>
          </div>
        </Alert>
      ))}
      <Modal open={!!paying} onClose={() => { setPaying(null); onChange(); }} title={`Pay for ${paying?.package_name || ""}`}>
        {paying && <PaymentFlow amount={paying.package_price} label="Pay with M-Pesa"
          start={(phone) => post(`/subscriptions/subscriptions/${paying.id}/renew/`, { phone })}
          onDone={() => setTimeout(() => { setPaying(null); onChange(); }, 1500)} />}
      </Modal>
    </>
  );
}
