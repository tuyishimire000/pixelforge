import { Sun, Moon, Monitor, LogOut } from "lucide-react";
import { useLocation, Link } from "react-router-dom";
import { useTheme } from "@/providers/theme-provider";
import { useAuth } from "@/providers/auth-provider";
import { SidebarTrigger } from "@/components/ui/sidebar";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/components/ui/breadcrumb";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { NotificationBell } from "@/components/layout/notification-bell";
import { CommandSearch } from "@/components/layout/command-search";
import { useBreadcrumbs } from "@/providers/breadcrumb-provider";

const ROUTE_LABELS: Record<string, string> = {
  "/": "Overview",
  "/tasks": "Tasks",
  "/stations": "Stations",
  "/qc": "QC",
  "/uploads": "Uploads",
  "/users": "Users",
};

function getRouteLabel(pathname: string): string {
  // Exact match first
  if (ROUTE_LABELS[pathname]) return ROUTE_LABELS[pathname]!;
  // Prefix match
  for (const [route, label] of Object.entries(ROUTE_LABELS)) {
    if (route !== "/" && pathname.startsWith(route)) return label;
  }
  return "Overview";
}

function getInitials(name: string): string {
  return name
    .split(/\s+/)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase() ?? "")
    .join("");
}

export function TopBar() {
  const { theme, setTheme } = useTheme();
  const themeCycle: Array<"light" | "dark" | "system"> = ["light", "dark", "system"];
  const currentIdx = themeCycle.indexOf((theme ?? "system") as typeof themeCycle[number]);
  const nextTheme = themeCycle[(currentIdx + 1) % themeCycle.length];
  const ThemeIcon = theme === "dark" ? Moon : theme === "system" ? Monitor : Sun;
  const { user, logout } = useAuth();
  const location = useLocation();
  const currentLabel = getRouteLabel(location.pathname);
  const { items: breadcrumbItems } = useBreadcrumbs();

  return (
    <header className="flex h-14 items-center gap-3 border-b border-border px-4">
      <SidebarTrigger />
      <Separator orientation="vertical" className="h-5" />

      <Breadcrumb>
        <BreadcrumbList>
          {breadcrumbItems.length > 0 ? (
            breadcrumbItems.map((item, index) => {
              const isLast = index === breadcrumbItems.length - 1;
              return (
                <span key={index} className="inline-flex items-center gap-1.5">
                  {index > 0 && <BreadcrumbSeparator />}
                  <BreadcrumbItem>
                    {isLast || !item.href ? (
                      <BreadcrumbPage>{item.label}</BreadcrumbPage>
                    ) : (
                      <BreadcrumbLink asChild>
                        <Link to={item.href}>{item.label}</Link>
                      </BreadcrumbLink>
                    )}
                  </BreadcrumbItem>
                </span>
              );
            })
          ) : (
            <BreadcrumbItem>
              <BreadcrumbPage>{currentLabel}</BreadcrumbPage>
            </BreadcrumbItem>
          )}
        </BreadcrumbList>
      </Breadcrumb>

      <div className="ml-auto flex items-center gap-2">
        <CommandSearch />
        <Button
          variant="ghost"
          size="icon"
          onClick={() => setTheme(nextTheme!)}
          title={`Theme: ${theme}`}
          aria-label={`Theme: ${theme}. Click for ${nextTheme}.`}
        >
          <ThemeIcon className="size-4" />
        </Button>

        <NotificationBell />

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon" className="rounded-full">
              <Avatar size="sm">
                <AvatarFallback className="text-[10px]">
                  {user ? getInitials(user.display_name) : "?"}
                </AvatarFallback>
              </Avatar>
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-56">
            <DropdownMenuLabel className="font-normal">
              <div className="flex flex-col gap-1">
                <p className="text-sm font-medium">
                  {user?.display_name ?? "Unknown"}
                </p>
                <p className="text-xs text-muted-foreground">
                  {user?.email ?? ""}
                </p>
              </div>
            </DropdownMenuLabel>
            <DropdownMenuSeparator />
            <DropdownMenuItem onClick={logout}>
              <LogOut className="size-4 mr-2" />
              Log out
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </header>
  );
}
