import { useEffect } from "react";
import { useBreadcrumbs } from "@/providers/breadcrumb-provider";
import type { BreadcrumbItem } from "@/providers/breadcrumb-provider";

export function useBreadcrumb(items: BreadcrumbItem[]) {
  const { setItems } = useBreadcrumbs();
  useEffect(() => {
    if (items.length > 0) {
      setItems(items);
    }
    return () => setItems([]);
  }, [JSON.stringify(items)]);
}
