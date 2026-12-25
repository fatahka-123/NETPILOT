/** Plain names for support ticket codes (status, priority, category) shared by the queue, the ticket panel and reports. */
export const TICKET_STATUS: Record<string, string> = { open: "Open", assigned: "Assigned", in_progress: "In progress",
  awaiting_customer: "Waiting for customer", escalated: "Escalated", resolved: "Resolved", closed: "Closed" };
export const TICKET_PRIORITY: Record<string, string> = { low: "Low", normal: "Normal", high: "High", urgent: "Urgent" };
export const TICKET_CATEGORY: Record<string, string> = { no_internet: "No internet", slow: "Slow internet", intermittent: "Keeps dropping",
  billing: "Billing / payment", payments: "Payments / M-Pesa", installation: "Installation", router: "Router / Wi-Fi", account: "Account",
  relocation: "Moving house", complaint: "Complaint", hotspot: "Hotspot / vouchers", security: "Security / CCTV",
  pppoe: "PPPoE / Static / OLT", sms: "SMS", feature: "Feature request", general: "General", other: "Other" };
export const opts = (m: Record<string, string>) => Object.entries(m).map(([value, label]) => ({ value, label }));
