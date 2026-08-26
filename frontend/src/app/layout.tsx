import type { Metadata } from "next";
import { Inter, Ubuntu } from "next/font/google";
import Link from "next/link";
import { ScanLine } from "lucide-react";
import "./globals.css";

const inter = Inter({
  variable: "--font-inter",
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
});

const ubuntu = Ubuntu({
  variable: "--font-ubuntu",
  subsets: ["latin"],
  weight: ["400", "500", "700"],
});

export const metadata: Metadata = {
  title: "Document Reader",
  description:
    "Read structured details from national IDs and driver's licenses.",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      {/* Browser extensions (Grammarly, password managers) stamp
          attributes onto <body> before React hydrates. Suppression here
          covers only body's own attributes, not its children. */}
      <body
        className={`${inter.variable} ${ubuntu.variable} antialiased`}
        suppressHydrationWarning
      >
        <div className="flex min-h-dvh flex-col">
          <header className="border-b border-line bg-paper">
            <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-3.5">
              <Link href="/" className="flex items-center gap-2.5">
                <span className="flex size-8 items-center justify-center rounded-lg bg-bg-dark text-white">
                  <ScanLine className="size-4" aria-hidden />
                </span>
                <span className="hidden font-display text-base font-bold text-fg-1 sm:block">
                  Document Reader
                </span>
              </Link>
              <nav className="flex items-center gap-0.5 text-sm font-semibold sm:gap-1">
                <NavLink href="/scan/national-id">National ID</NavLink>
                <NavLink href="/scan/drivers-license">Driver&rsquo;s License</NavLink>
                <NavLink href="/scans">History</NavLink>
              </nav>
            </div>
          </header>
          <main className="mx-auto w-full max-w-6xl flex-1 px-5 py-8">
            {children}
          </main>
          <footer className="border-t border-line bg-paper">
            <div className="mx-auto max-w-6xl px-5 py-4 text-xs text-fg-3">
              Documents are read on the server and stored unencrypted. Do not
              upload anything you would not put in a shared folder.
            </div>
          </footer>
        </div>
      </body>
    </html>
  );
}

function NavLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <Link
      href={href}
      className="rounded-md px-2 py-2 whitespace-nowrap text-fg-2 transition-colors hover:bg-bg-sunken hover:text-fg-1 sm:px-3"
    >
      {children}
    </Link>
  );
}
