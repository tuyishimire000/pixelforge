"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import type { CategoryGroup } from "@/types/catalog";
import { usePathname } from "next/navigation";
import { SidebarContent } from "./SidebarContent";

interface MobileNavProps {
  categories: CategoryGroup[];
}

export default function MobileNav({ categories }: MobileNavProps) {
  const [open, setOpen] = useState(false);
  const pathname = usePathname();

  // Close drawer on route change
  useEffect(() => {
    setOpen(false);
  }, [pathname]);

  // Lock body scroll when drawer is open
  useEffect(() => {
    if (open) {
      document.body.style.overflow = "hidden";
    } else {
      document.body.style.overflow = "";
    }
    return () => {
      document.body.style.overflow = "";
    };
  }, [open]);

  const close = useCallback(() => setOpen(false), []);
  const homeHref = pathname.startsWith("/teleop") ? "/teleop" : "/ego";

  return (
    <>
      {/* Mobile header bar */}
      <header className="flex md:hidden items-center gap-3 px-4 py-3 border-b border-border bg-card/50 backdrop-blur-[var(--glass-blur)] font-sans flex-shrink-0">
        <button
          onClick={() => setOpen(true)}
          className="flex items-center justify-center w-8 h-8 -ml-1 rounded-lg hover:bg-hover transition-colors"
          aria-label="Open menu"
        >
          <svg width="18" height="18" viewBox="0 0 18 18" fill="none" className="text-foreground">
            <path d="M2.5 4.5h13M2.5 9h13M2.5 13.5h13" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
          </svg>
        </button>

        <Link href={homeHref} className="flex items-center gap-3">
          <img src="/logo.svg" alt="Verlet" className="w-6 h-6 flex-shrink-0" />
          <span className="text-sm font-semibold text-foreground tracking-tight">
            Verlet Data
          </span>
        </Link>
      </header>

      {/* Overlay */}
      <div
        className={[
          "fixed inset-0 z-40 bg-black/50 transition-opacity duration-200 md:hidden",
          open ? "opacity-100" : "opacity-0 pointer-events-none",
        ].join(" ")}
        onClick={close}
        aria-hidden="true"
      />

      {/* Slide-out drawer */}
      <aside
        className={[
          "fixed inset-y-0 left-0 z-50 w-72 flex flex-col bg-background border-r border-border transition-transform duration-200 ease-out md:hidden",
          open ? "translate-x-0" : "-translate-x-full",
        ].join(" ")}
      >
        {/* Drawer header */}
        <div className="flex items-center justify-between px-4 py-4 border-b border-border">
          <Link href={homeHref} className="flex items-center gap-2.5" onClick={close}>
            <img src="/logo.svg" alt="Verlet" className="w-7 h-7 flex-shrink-0" />
            <span className="text-sm font-semibold text-foreground tracking-tight">
              Verlet Data
            </span>
          </Link>
          <button
            onClick={close}
            className="flex items-center justify-center w-8 h-8 rounded-lg hover:bg-hover transition-colors"
            aria-label="Close menu"
          >
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" className="text-muted-foreground">
              <path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
            </svg>
          </button>
        </div>

        <SidebarContent categories={categories} onNavigate={close} />
      </aside>
    </>
  );
}
