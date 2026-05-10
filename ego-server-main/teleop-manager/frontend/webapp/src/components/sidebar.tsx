"use client"

import * as React from "react"
import { ChevronLeft, ChevronRight, Home, BarChart2, Settings, HelpCircle } from "lucide-react"
import { SidebarItem } from "@/components/sidebar-item"
import { Separator } from "@/components/ui/separator"
import { Button } from "@/components/ui/button"

import { cn } from "@/lib/utils"

interface SidebarProps extends React.ComponentProps<"aside"> {
  defaultCollapsed?: boolean
}

function Sidebar({ defaultCollapsed = false, className, ...props }: SidebarProps) {
  const [collapsed, setCollapsed] = React.useState(defaultCollapsed)

  return (
    <aside
      data-slot="sidebar"
      className={cn(
        "flex flex-col h-full bg-card backdrop-blur-[var(--glass-blur)] border-r border-border transition-[width] duration-300",
        collapsed ? "w-[60px]" : "w-[220px]",
        className
      )}
      style={{ transitionTimingFunction: "cubic-bezier(0.22, 1, 0.36, 1)" }}
      {...props}
    >
      <div className="flex flex-col flex-1 py-3 px-2 gap-0.5">
        <SidebarItem icon={Home} label="Home" href="#" active collapsed={collapsed} />
        <SidebarItem icon={BarChart2} label="Analytics" href="#" collapsed={collapsed} />
        <SidebarItem icon={Settings} label="Settings" href="#" collapsed={collapsed} />

        <Separator className="my-3" />

        <SidebarItem icon={HelpCircle} label="Help" href="#" collapsed={collapsed} />
      </div>

      <div className="border-t border-border p-2">
        <Button
          variant="ghost"
          size="icon"
          onClick={() => setCollapsed(!collapsed)}
          className={cn("w-full", collapsed ? "justify-center" : "justify-end")}
        >
          {collapsed ? <ChevronRight className="size-4" /> : <ChevronLeft className="size-4" />}
        </Button>

        {!collapsed && (
          <div className="flex items-center gap-2.5 px-3 py-2 mt-1">
            <div className="size-7 rounded-full bg-highlight/20 flex items-center justify-center text-[11px] font-semibold text-highlight">
              V
            </div>
            <div className="flex flex-col">
              <span className="text-[12px] font-medium">Verlet</span>
              <span className="text-[10px] text-muted-foreground">workspace</span>
            </div>
          </div>
        )}
      </div>
    </aside>
  )
}

export { Sidebar }
