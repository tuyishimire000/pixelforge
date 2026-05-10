// TanStack Query client provider with sensible defaults.

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { toast } from "sonner";
import { ApiError } from "@/lib/api-client";
import type { ReactNode } from "react";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 60 * 1000, // 60 seconds — reduces redundant refetches
      retry: 1,
      refetchOnWindowFocus: false, // opt-in per query; global=true hammers the API on tab switch
    },
    mutations: {
      onError: (err: Error) => {
        toast.error(
          err instanceof ApiError ? err.message : "An error occurred"
        );
      },
    },
  },
});

export function QueryProvider({ children }: { children: ReactNode }) {
  return (
    <QueryClientProvider client={queryClient}>
      {children}
    </QueryClientProvider>
  );
}
