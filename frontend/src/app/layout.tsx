import type { Metadata } from "next";
import "./globals.css";
import { AuthProvider } from "@/components/auth/AuthProvider";

export const metadata: Metadata = {
  title: "ATLAS Enterprise AI",
  description: "Enterprise Knowledge and Workflow Assistant",
  icons: { icon: "/favicon.ico" },
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="dark" suppressHydrationWarning>
      <body className="font-sans antialiased min-h-screen bg-background">
        <AuthProvider>{children}</AuthProvider>
      </body>
    </html>
  );
}
