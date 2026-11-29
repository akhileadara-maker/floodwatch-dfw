import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "FloodWatch DFW",
  description: "Predicting low-water crossing floods in Dallas-Fort Worth 1 to 3 hours ahead.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
