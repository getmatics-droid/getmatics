import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "getmatics",
  description: "Ask ChatGPT about your Google Ads performance.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
