declare module "/rerun/index.js" {
  export class WebViewer {
    start(
      rrd: string | string[] | null,
      parent?: HTMLElement,
      options?: {
        width?: string;
        height?: string;
        hide_welcome_screen?: boolean;
        base_url?: string;
        allow_fullscreen?: boolean;
      }
    ): Promise<void>;
    stop(): void;
    open(rrd: string | string[]): void;
    close(rrd: string | string[]): void;
    override_panel_state(panel: string, state: string): void;
    toggle_panel_overrides(value?: boolean): void;
  }
}
