import type { Metadata, Viewport } from "next";
import { ToastProvider } from "@/components/ui";
import { AuthProvider } from "@/lib/auth";
import "./globals.css";


export const metadata: Metadata = {
  title: { default: "NetPilot — Intelligent Connectivity. Smarter Living.", template: "%s · NetPilot" },
  description: "Fast, reliable home and business internet in Kenya, with M-Pesa payments, smart home, security, cloud and learning — all in one place.",
  manifest: "/manifest.webmanifest",
  metadataBase: new URL(process.env.NEXT_PUBLIC_SITE_URL || "https://netpilot.co.ke"),
  openGraph: { type: "website", siteName: "NetPilot", locale: "en_KE" },
};
export const viewport: Viewport = { themeColor: "#0B1F4D", width: "device-width", initialScale: 1 };

const themeScript = `try{var t=localStorage.getItem('netpilot.theme');if(t==='dark'||(!t&&matchMedia('(prefers-color-scheme: dark)').matches))document.documentElement.classList.add('dark')}catch(e){}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: themeScript }} /></head>
      <body>
        <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[100] focus:rounded-lg focus:bg-white focus:px-4 focus:py-2">Skip to content</a>
        <AuthProvider><ToastProvider>{children}</ToastProvider></AuthProvider>
      </body>
    </html>
  );
}
