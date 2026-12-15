/** @type {import('next').NextConfig} */
const backend = process.env.BACKEND_URL || "http://localhost:8000";
const nextConfig = {
  reactStrictMode: true,
  output: "standalone",
  poweredByHeader: false,
  // Django URLs end in "/"; stop Next from redirecting them to the slash-less form.
  skipTrailingSlashRedirect: true,
  async rewrites() {
    // In development the Next.js server proxies API calls to Django so the browser talks to one origin.
    return [
      { source: "/api/:path*/", destination: `${backend}/api/:path*/` },
      { source: "/api/:path*", destination: `${backend}/api/:path*` },
      { source: "/media/:path*", destination: `${backend}/media/:path*` },
      { source: "/static/:path*", destination: `${backend}/static/:path*` },
      { source: "/django-admin/:path*", destination: `${backend}/django-admin/:path*` },
      { source: "/health/", destination: `${backend}/health/` },
    ];
  },
  async redirects() {
    // Addresses customers often type or remember from other ISPs' portals.
    return [
      { source: "/portal/billing", destination: "/portal/payments", permanent: false },
      { source: "/portal/bills", destination: "/portal/payments", permanent: false },
      { source: "/portal/notifications", destination: "/portal", permanent: false },
      { source: "/portal/speedtest", destination: "/portal/internet", permanent: false },
      { source: "/portal/speed-test", destination: "/portal/internet", permanent: false },
    ];
  },
  async headers() {
    return [{
      source: "/(.*)",
      headers: [
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        { key: "X-Frame-Options", value: "DENY" },
        { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(self)" },
        // Browsers must always use HTTPS for this site (only sent over HTTPS, so local development is unaffected).
        { key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" },
        // No framing, no plugins, no <base> hijacking. Scripts stay as Next.js needs them; the Wi-Fi page may still
        // hand the guest back to the router's http:// sign-in form.
        { key: "Content-Security-Policy", value: "frame-ancestors 'none'; base-uri 'self'; object-src 'none'" },
      ],
    }];
  },
};
export default nextConfig;
