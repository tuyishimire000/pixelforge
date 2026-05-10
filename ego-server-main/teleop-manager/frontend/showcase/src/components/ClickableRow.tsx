"use client";

import { useRouter } from "next/navigation";
import { useCallback } from "react";

interface ClickableRowProps {
  href: string;
  children: React.ReactNode;
}

export function ClickableRow({ href, children }: ClickableRowProps) {
  const router = useRouter();

  const handleClick = useCallback(
    (e: React.MouseEvent<HTMLTableRowElement>) => {
      // Don't navigate if user is selecting text
      const selection = window.getSelection();
      if (selection && selection.toString().length > 0) return;

      e.preventDefault();
      router.push(href);
    },
    [href, router]
  );

  return (
    <tr
      role="link"
      tabIndex={0}
      onClick={handleClick}
      onKeyDown={(e) => {
        if (e.key === "Enter") router.push(href);
      }}
      className="border-b border-separator last:border-b-0 hover:bg-hover transition-colors cursor-pointer"
    >
      {children}
    </tr>
  );
}
