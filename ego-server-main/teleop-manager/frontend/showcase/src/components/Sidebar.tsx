"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { CategoryGroup } from "@/types/catalog";
import { SidebarContent } from "./SidebarContent";
import { LicenseBadge } from "./LicenseBadge";

interface SidebarProps {
  categories: CategoryGroup[];
}

export default function Sidebar({ categories }: SidebarProps) {
  const pathname = usePathname();
  const homeHref = pathname.startsWith("/teleop") ? "/teleop" : "/ego";

  return (
    <aside className="hidden md:flex md:w-56 lg:w-64 flex-shrink-0 h-screen flex-col border-r border-border bg-card/50 backdrop-blur-[var(--glass-blur)] font-sans">
      {/* Logo */}
      <Link href={homeHref} className="flex items-center gap-2.5 px-4 py-4 border-b border-border">
        <img src="/logo.svg" alt="Verlet" className="w-7 h-7 flex-shrink-0" />
        <span className="text-sm font-semibold text-foreground tracking-tight">
          Verlet Data
        </span>
      </Link>

      <SidebarContent categories={categories} />

      <LicenseBadge />
    </aside>
  );
}
