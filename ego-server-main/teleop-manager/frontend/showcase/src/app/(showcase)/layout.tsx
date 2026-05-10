import Sidebar from "@/components/Sidebar";
import MobileNav from "@/components/MobileNav";
import { buildCatalog } from "@/lib/catalog";
import { cookies } from "next/headers";

export const dynamic = "force-dynamic";

export default async function ShowcaseLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const cookieStore = await cookies();
  const token = cookieStore.get("access_token")?.value ?? "";

  let catalog;
  try {
    catalog = await buildCatalog(token);
  } catch {
    catalog = { tasks: [], categories: [] };
  }

  return (
    <div className="flex h-screen overflow-hidden">
      {/* Desktop sidebar — hidden on mobile */}
      <Sidebar categories={catalog.categories} />

      {/* Main content */}
      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
        {/* Mobile header + drawer — hidden on desktop */}
        <MobileNav categories={catalog.categories} />

        <main className="flex-1 overflow-auto">
          {children}
        </main>
      </div>
    </div>
  );
}
