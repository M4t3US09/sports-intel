import type { Metadata, Viewport } from "next";
import "./globals.css";
import Shell from "@/components/shell";

export const metadata: Metadata = {
  title: "Sports Intelligence",
  description: "AI sports analytics: NBA and European football projections, accuracy tracking and market comparison.",
  appleWebApp: { capable: true, title: "Sports Intel", statusBarStyle: "black" },
  robots: { index: false, follow: false },
};

export const viewport: Viewport = { themeColor: "#0b0e12", width: "device-width", initialScale: 1, viewportFit: "cover" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full">
        <Shell>{children}</Shell>
      </body>
    </html>
  );
}
