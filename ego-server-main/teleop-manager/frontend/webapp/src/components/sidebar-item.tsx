import * as React from "react"
import type { LucideIcon } from "lucide-react"
import { Tooltip, TooltipTrigger, TooltipContent } from "@/components/ui/tooltip"

import { cn } from "@/lib/utils"

interface SidebarItemProps extends React.ComponentProps<"a"> {
  icon: LucideIcon
  label: string
  href?: string
  active?: boolean
  collapsed?: boolean
}

function SidebarItem({
  icon: Icon,
  label,
  href = "#",
  active = false,
  collapsed = false,
  className,
  ...props
}: SidebarItemProps) {
  const content = (
    <a
      href={href}
      data-slot="sidebar-item"
      className={cn(
        "flex items-center gap-2.5 rounded-[10px] px-3 py-[9px] text-[13px] font-medium font-sans transition-colors",
        active
          ? "text-highlight bg-highlight-soft"
          : "text-muted-foreground hover:text-foreground hover:bg-hover",
        collapsed && "justify-center px-0",
        className
      )}
      {...props}
    >
      <Icon className="size-4 shrink-0" />
      {!collapsed && <span>{label}</span>}
    </a>
  )

  if (collapsed) {
    return (
      <Tooltip>
        <TooltipTrigger asChild>{content}</TooltipTrigger>
        <TooltipContent>{label}</TooltipContent>
      </Tooltip>
    )
  }

  return content
}

export { SidebarItem }
export type { SidebarItemProps }
