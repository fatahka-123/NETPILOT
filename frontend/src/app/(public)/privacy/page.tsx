export const metadata = { title: "Privacy notice" };
export default function Privacy() {
  return (
    <div className="prose mx-auto max-w-3xl px-4 py-16 dark:prose-invert sm:px-6">
      <h1 className="text-4xl font-bold">Privacy notice</h1>
      <div className="mt-6 space-y-4 text-slate-600 dark:text-slate-300">
        <p>NetPilot processes personal data in line with the Kenya Data Protection Act, 2019.</p>
        <p><strong>What we collect:</strong> account details (name, phone, email), service location (GPS only with your consent), payment records, support conversations, and network data needed to deliver service (connection status, usage totals, device MAC addresses on managed equipment).</p>
        <p><strong>What we never do:</strong> inspect the content of your browsing or encrypted traffic, or sell your data.</p>
        <p><strong>Retention:</strong> payment records are kept as required by tax law; other data is kept only as long as needed (see our retention schedule in your account).</p>
        <p><strong>Your rights:</strong> you can request a copy of your data, correction or deletion from Account → Privacy. Some records (e.g. payments) must be retained by law and will be anonymised where possible.</p>
        <p><strong>Contact:</strong> privacy@netpilot.co.ke</p>
      </div>
    </div>
  );
}
