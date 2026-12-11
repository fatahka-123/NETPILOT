import type { Metadata, Viewport } from "next";
import { ToastProvider } from "@/components/ui";
import { DialogHost } from "@/components/Dialogs";
import { PwaInit } from "@/components/AppInstall";
import { AuthProvider } from "@/lib/auth";
import { appearanceScript } from "@/lib/theme-script";
import "./globals.css";


export const metadata: Metadata = {
  title: { default: "NetPilot — Intelligent Connectivity. Smarter Living.", template: "%s · NetPilot" },
  description: "Fast, reliable home and business internet in Kenya, with M-Pesa payments, smart home, security, cloud and learning — all in one place.",
  manifest: "/manifest.webmanifest",
  applicationName: "NetPilot",
  appleWebApp: { capable: true, title: "NetPilot", statusBarStyle: "black-translucent" },
  icons: { icon: [{ url: "/favicon.ico", sizes: "any" }, { url: "/brand/favicon-32.png", type: "image/png", sizes: "32x32" }, { url: "/icons/icon-192.png", sizes: "192x192" }],
           apple: [{ url: "/icons/apple-touch-icon.png", sizes: "180x180" }] },
  metadataBase: new URL(process.env.NEXT_PUBLIC_SITE_URL || "https://netpilot.co.ke"),
  openGraph: { type: "website", siteName: "NetPilot", locale: "en_KE" },
};
export const viewport: Viewport = { themeColor: "#0B1F4D", width: "device-width", initialScale: 1 };


export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" data-theme="netpilot" data-cards="nordic" data-canvas="clean" data-radius="smooth" data-depth="soft" data-density="comfortable" data-text="normal" suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: appearanceScript }} /></head>
      <body>
        <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[100] focus:rounded-lg focus:bg-white focus:px-4 focus:py-2">Skip to content</a>
        <AuthProvider><ToastProvider>{children}<DialogHost /><PwaInit /></ToastProvider></AuthProvider>
      </body>
    </html>
  );
}
