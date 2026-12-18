"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { Trash2 } from "lucide-react";
import { Alert, Button, Input, Loading, Modal, useToast } from "@/components/ui";
import { api, get } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const OWNERS = ["isp_owner", "super_admin"];

/** Only the owner and super admins may delete a router. */
export function useCanDeleteRouter() {
  const { user } = useAuth();
  return !!user && OWNERS.includes(user.role);
}

/**
 * Delete-router window. NetPilot first lists what depends on the router: customers, hotspot venues or OLTs block the
 * delete until they're moved. When nothing does, the owner types the router's name to confirm.
 */
export function DeleteRouterDialog({ router, onClose, onDeleted }: { router: { id: number; name: string } | null; onClose: () => void; onDeleted: () => void }) {
  const toast = useToast();
  const [check, setCheck] = useState<any>(null);
  const [error, setError] = useState("");
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setCheck(null); setError(""); setTyped("");
    if (router) get(`/network/routers/${router.id}/delete-check/`).then(setCheck).catch((e) => setError(e.message));
  }, [router]);
  if (!router) return null;
  const remove = async () => {
    setBusy(true);
    try {
      await api(`/network/routers/${router.id}/`, { method: "DELETE", json: { confirm_name: typed.trim() } });
      toast(`${router.name} deleted`);
      onDeleted();
      onClose();
    } catch (e: any) { setError(e.message); }
    setBusy(false);
  };
  const fixLink: Record<string, { href: string; label: string }> = {
    customers: { href: "/admin/ops/bulk-actions/transfer-router", label: "Open Transfer Router" },
    hotspot_venues: { href: "/admin/hotspot/locations", label: "Open hotspot locations" },
    olts: { href: "/admin/devices/olts", label: "Open OLTs" },
  };
  return (
    <Modal open onClose={onClose} title={`Delete router ${router.name}`}>
      {error && <Alert tone="error" className="mb-3">{error}</Alert>}
      {!check && !error && <Loading />}
      {check && !check.can_delete && (
        <div className="space-y-3" data-testid="router-delete-blocked">
          <p className="text-sm">This router can&apos;t be deleted yet, because others still depend on it:</p>
          {check.blockers.map((b: any) => (
            <Alert key={b.kind} tone="warning">
              <div className="font-medium">{b.label}</div>
              <div className="text-sm">{b.fix}</div>
              {fixLink[b.kind] && <Link className="mt-1 inline-block text-sm font-medium text-electric-600 underline" href={fixLink[b.kind].href}>{fixLink[b.kind].label} →</Link>}
            </Alert>
          ))}
          <div className="flex justify-end"><Button variant="outline" onClick={onClose}>Close</Button></div>
        </div>
      )}
      {check && check.can_delete && (
        <div className="space-y-3" data-testid="router-delete-confirm">
          <p className="text-sm">No customers, hotspot venues or OLTs use this router. Deleting it can&apos;t be undone.</p>
          {(check.removed.length > 0 || check.child_routers > 0) && (
            <ul className="list-disc pl-5 text-sm text-slate-600 dark:text-slate-300">
              {check.removed.map((x: any) => <li key={x.label}>{x.count} {x.label} will be deleted with it</li>)}
              {check.child_routers > 0 && <li>{check.child_routers} router(s) connected under it will stay, without a parent</li>}
            </ul>
          )}
          <label className="block text-sm font-medium">Type <span className="font-mono">{router.name}</span> to confirm
            <Input className="mt-1" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={router.name} autoFocus aria-label="Router name" />
          </label>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={onClose}>Cancel</Button>
            <Button variant="danger" disabled={busy || typed.trim() !== router.name} onClick={remove}><Trash2 className="h-4 w-4" />Delete router</Button>
          </div>
        </div>
      )}
    </Modal>
  );
}
