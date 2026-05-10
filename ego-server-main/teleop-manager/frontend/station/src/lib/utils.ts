import { type ClassValue, clsx } from "clsx"
import { twMerge } from "tailwind-merge"
import type { CommandError } from "@/lib/tauri"

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

/** Extract a human-readable message from a Tauri command error. */
export function errorMessage(err: unknown): string {
  if (typeof err === "object" && err !== null && "message" in err) {
    return (err as CommandError).message;
  }
  if (typeof err === "string") return err;
  return "An unknown error occurred";
}

/** Sanitize a string into a valid, filesystem-safe dataset directory name. */
export function sanitizeDatasetName(name: string): string {
  return (
    name
      .toLowerCase()
      .replace(/[^a-z0-9\s-]/g, "")
      .replace(/\s+/g, "-")
      .replace(/-+/g, "-")
      .replace(/^-|-$/g, "") || "unnamed"
  );
}
