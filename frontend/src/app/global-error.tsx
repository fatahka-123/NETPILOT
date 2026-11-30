"use client";
/** Last-resort error screen when the root layout itself fails. */
export default function GlobalError({ reset }: { error: Error; reset: () => void }) {
  return (
    <html lang="en"><body style={{ fontFamily: "system-ui, sans-serif", display: "flex", minHeight: "100vh", alignItems: "center", justifyContent: "center", background: "#f8fafc", margin: 0 }}>
      <div style={{ textAlign: "center", padding: 24 }}>
        <h1 style={{ color: "#0B1F4D" }}>NetPilot hit a problem</h1>
        <p style={{ color: "#64748b" }}>Please reload the page.</p>
        <button onClick={() => { reset(); window.location.reload(); }} style={{ background: "#1E7BFF", color: "#fff", border: 0, borderRadius: 12, padding: "10px 18px", fontWeight: 600, cursor: "pointer" }}>Reload</button>
      </div>
    </body></html>
  );
}
