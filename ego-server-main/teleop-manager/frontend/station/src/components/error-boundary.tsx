import { Component, type ReactNode } from "react";
import { AlertCircle, RotateCcw } from "lucide-react";

interface Props {
  children: ReactNode;
  /** Optional fallback UI. If omitted, a default recovery screen is shown. */
  fallback?: ReactNode;
  /** Called when the boundary catches an error. */
  onError?: (error: Error, errorInfo: React.ErrorInfo) => void;
  /** If true, shows a compact inline error instead of full-page. */
  inline?: boolean;
}

interface State {
  hasError: boolean;
  error: Error | null;
}

/**
 * React error boundary that prevents a single component crash from
 * blanking the entire app. Use around page routers and high-risk
 * subtrees (camera grids, recording views).
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, error: null };

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, errorInfo: React.ErrorInfo) {
    console.error("[ErrorBoundary]", error, errorInfo);
    this.props.onError?.(error, errorInfo);
  }

  handleReset = () => {
    this.setState({ hasError: false, error: null });
  };

  render() {
    if (this.state.hasError) {
      if (this.props.fallback) return this.props.fallback;

      if (this.props.inline) {
        return (
          <div className="flex items-center gap-2 p-3 rounded-lg border border-destructive/30 bg-destructive/5">
            <AlertCircle className="size-4 text-destructive shrink-0" />
            <span className="text-[12px] text-destructive truncate">
              {this.state.error?.message ?? "Component error"}
            </span>
            <button
              type="button"
              onClick={this.handleReset}
              className="ml-auto shrink-0 inline-flex items-center gap-1 rounded border border-border px-2 py-0.5 text-[11px] text-muted-foreground hover:bg-accent"
            >
              <RotateCcw className="size-3" />
              Retry
            </button>
          </div>
        );
      }

      return (
        <div className="flex flex-col items-center justify-center h-full gap-4 p-8">
          <AlertCircle className="size-8 text-destructive" />
          <div className="text-center space-y-1">
            <h2 className="text-lg font-medium">Something went wrong</h2>
            <p className="text-sm text-muted-foreground max-w-md">
              {this.state.error?.message ?? "An unexpected error occurred."}
            </p>
          </div>
          <button
            type="button"
            onClick={this.handleReset}
            className="inline-flex items-center gap-2 rounded-md border border-border px-4 py-2 text-sm hover:bg-accent transition-colors"
          >
            <RotateCcw className="size-4" />
            Try Again
          </button>
        </div>
      );
    }

    return this.props.children;
  }
}
