// Ego section layout: sidebar (dataset/episode tree) + main content area.

import { Suspense } from "react";
import { Outlet } from "react-router-dom";
import { EgoSidebar } from "./ego-sidebar";

export function EgoLayout() {
  return (
    <div className="flex -m-6 h-[calc(100%+3rem)] overflow-hidden">
      <EgoSidebar />
      <div className="flex-1 min-w-0 overflow-auto p-6">
        <Suspense>
          <Outlet />
        </Suspense>
      </div>
    </div>
  );
}
