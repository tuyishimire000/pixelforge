import {
  Globe,
  LayoutDashboard,
  ListTodo,
  Monitor,
  Brain,
  ShieldCheck,
  Upload,
  Users,
  ClipboardList,
  FileCheck,
  Settings,
  Eye,
  ClipboardCheck,
  Database,
  Scissors,
  CalendarDays,
  BarChart3,
  PlayCircle,
} from "lucide-react";
import { Link, useLocation } from "react-router-dom";
import { VerletLogo } from "@/components/verlet-logo";

import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
  SidebarTrigger,
} from "@/components/ui/sidebar";
import { useRole } from "@/hooks/use-role";

interface NavItem {
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  href: string;
  roles: string[];
}

interface NavSection {
  label: string | null;
  items: NavItem[];
}

const NAV_SECTIONS: NavSection[] = [
  {
    label: null,
    items: [
      { label: "Overview", icon: LayoutDashboard, href: "/", roles: ["admin", "manager", "operator", "annotator"] },
      { label: "My Work", icon: ClipboardList, href: "/my/work", roles: ["operator", "annotator", "manager"] },
    ],
  },
  {
    label: "Manage",
    items: [
      { label: "Tasks", icon: ListTodo, href: "/tasks", roles: ["admin", "manager"] },
      { label: "Stations", icon: Monitor, href: "/stations", roles: ["admin", "manager"] },
      { label: "Models", icon: Brain, href: "/models", roles: ["admin", "manager"] },
      { label: "Schedules", icon: CalendarDays, href: "/schedules", roles: ["admin", "manager"] },
      { label: "Productivity", icon: BarChart3, href: "/productivity", roles: ["admin", "manager"] },
      { label: "Datasets", icon: Database, href: "/datasets", roles: ["admin", "manager"] },
      { label: "Showcase", icon: Globe, href: "/showcase", roles: ["admin", "manager"] },
    ],
  },
  {
    label: "Review",
    items: [
      { label: "QC Dashboard", icon: ShieldCheck, href: "/qc", roles: ["admin", "manager"] },
      { label: "Teleop Review", icon: PlayCircle, href: "/qc/review", roles: ["admin", "manager", "operator", "annotator"] },
      { label: "Ego Review", icon: Scissors, href: "/ego/segment", roles: ["admin", "manager", "operator", "annotator"] },
      { label: "Annotation Review", icon: FileCheck, href: "/annotations/review", roles: ["admin", "manager"] },
    ],
  },
  {
    label: "Ego Data",
    items: [
      { label: "Datasets", icon: Eye, href: "/ego", roles: ["admin", "manager"] },
      { label: "Review Queue", icon: ClipboardCheck, href: "/ego/review", roles: ["admin", "manager"] },
    ],
  },
  {
    label: "Admin",
    items: [
      { label: "Uploads", icon: Upload, href: "/uploads", roles: ["admin", "manager"] },
      { label: "Users", icon: Users, href: "/users", roles: ["admin", "manager"] },
    ],
  },
];

const SETTINGS_ITEM: NavItem = {
  label: "Settings", icon: Settings, href: "/settings", roles: ["admin", "manager", "operator"],
};

export function AppSidebar() {
  const location = useLocation();
  const { role } = useRole();

  const allItems = NAV_SECTIONS.flatMap((s) => s.items);

  function isActive(href: string): boolean {
    if (href === "/") return location.pathname === "/";
    const moreSpecific = allItems.some(
      (other) =>
        other.href !== href &&
        other.href.startsWith(href) &&
        location.pathname.startsWith(other.href),
    );
    if (moreSpecific) return false;
    return location.pathname.startsWith(href);
  }

  function renderItem(item: NavItem) {
    const active = isActive(item.href);
    return (
      <SidebarMenuItem key={item.href}>
        <SidebarMenuButton
          asChild
          isActive={active}
          tooltip={item.label}
          className={
            active
              ? "bg-highlight-soft text-highlight hover:bg-highlight-soft hover:text-highlight"
              : ""
          }
        >
          <Link to={item.href}>
            <item.icon className="size-4" />
            <span>{item.label}</span>
          </Link>
        </SidebarMenuButton>
      </SidebarMenuItem>
    );
  }

  return (
    <Sidebar collapsible="icon">
      <SidebarHeader className="px-3 py-4 group-data-[collapsible=icon]:px-0 group-data-[collapsible=icon]:flex group-data-[collapsible=icon]:justify-center">
        <Link to="/" className="flex items-center gap-2 group-data-[collapsible=icon]:justify-center">
          <VerletLogo className="size-7 shrink-0" />
          <span className="font-serif text-lg tracking-tight truncate group-data-[collapsible=icon]:hidden">
            Verlet
          </span>
        </Link>
      </SidebarHeader>

      <SidebarContent>
        {NAV_SECTIONS.map((section) => {
          const visibleItems = section.items.filter((item) => item.roles.includes(role));
          if (visibleItems.length === 0) return null;

          return (
            <SidebarGroup key={section.label ?? "_top"}>
              {section.label && (
                <SidebarGroupLabel>{section.label}</SidebarGroupLabel>
              )}
              <SidebarGroupContent>
                <SidebarMenu>
                  {visibleItems.map(renderItem)}
                </SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>
          );
        })}
      </SidebarContent>

      <SidebarFooter>
        {SETTINGS_ITEM.roles.includes(role) && (
          <SidebarMenu>
            {renderItem(SETTINGS_ITEM)}
          </SidebarMenu>
        )}
        <SidebarTrigger className="w-full" />
      </SidebarFooter>

      <SidebarRail />
    </Sidebar>
  );
}
