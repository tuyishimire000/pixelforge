"use client";

import { useState } from "react";
import { LicenseNotice } from "./LicenseBadge";

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);

  return (
    <button
      onClick={() => {
        navigator.clipboard.writeText(text);
        setCopied(true);
        setTimeout(() => setCopied(false), 2000);
      }}
      className="absolute right-2 top-1/2 -translate-y-1/2 text-[10px] font-sans font-medium px-2 py-1 rounded-md bg-white/[0.06] hover:bg-white/[0.1] text-muted-foreground hover:text-foreground transition-colors"
    >
      {copied ? "Copied" : "Copy"}
    </button>
  );
}

function CodeBlock({ children }: { children: string }) {
  return (
    <div className="relative group">
      <pre className="bg-black/30 rounded-lg px-4 py-3 pr-16 text-[13px] font-mono text-foreground overflow-x-auto">
        <code>{children}</code>
      </pre>
      <CopyButton text={children} />
    </div>
  );
}

interface DownloadPanelProps {
  mode?: "ego" | "teleop";
  /** A real task/category name to use in the example CLI command */
  exampleTask?: string;
}

export default function DownloadPanel({ mode = "ego", exampleTask }: DownloadPanelProps) {
  const [expanded, setExpanded] = useState(false);

  const isEgo = mode === "ego";

  return (
    <div className="bg-card backdrop-blur-[var(--glass-blur)] border border-border rounded-xl overflow-hidden mb-6">
      <button
        onClick={() => setExpanded(!expanded)}
        className="w-full px-5 py-3.5 flex items-center justify-between hover:bg-white/[0.02] transition-colors"
      >
        <div className="flex items-center gap-3">
          <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-highlight/10">
            <svg
              width="16"
              height="16"
              viewBox="0 0 16 16"
              fill="none"
              className="text-highlight"
            >
              <path
                d="M8 1v10m0 0L4.5 7.5M8 11l3.5-3.5M2 14h12"
                stroke="currentColor"
                strokeWidth="1.5"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </div>
          <div className="text-left">
            <span className="text-sm font-semibold text-foreground">
              Download this dataset
            </span>
            <span className="text-xs text-muted-foreground ml-2">
              via CLI
            </span>
          </div>
        </div>
        <svg
          width="16"
          height="16"
          viewBox="0 0 16 16"
          fill="none"
          className={`text-muted-foreground transition-transform ${expanded ? "rotate-180" : ""}`}
        >
          <path
            d="M4 6l4 4 4-4"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </button>

      {expanded && (
        <div className="px-5 pb-5 border-t border-separator">
          <div className="mt-4 flex flex-col gap-4">
            {/* Step 1 */}
            <div>
              <div className="flex items-center gap-2 mb-2">
                <span className="flex items-center justify-center w-5 h-5 rounded-full bg-highlight/15 text-highlight text-[11px] font-semibold font-sans">
                  1
                </span>
                <span className="text-sm font-medium text-foreground">
                  Install
                </span>
              </div>
              <CodeBlock>pip install verlet</CodeBlock>
              <p className="text-xs text-muted-foreground mt-1.5 ml-7">
                Or: <code className="text-[12px] font-mono bg-white/[0.04] px-1.5 py-0.5 rounded">curl -sSL https://raw.githubusercontent.com/verlet-robotics/verlet-cli/main/install.sh | bash</code>
              </p>
            </div>

            {/* Step 2 */}
            <div>
              <div className="flex items-center gap-2 mb-2">
                <span className="flex items-center justify-center w-5 h-5 rounded-full bg-highlight/15 text-highlight text-[11px] font-semibold font-sans">
                  2
                </span>
                <span className="text-sm font-medium text-foreground">
                  Authenticate
                </span>
              </div>
              <CodeBlock>verlet login</CodeBlock>
              <p className="text-xs text-muted-foreground mt-1.5 ml-7">
                Enter the same access code you used to log in here.
              </p>
            </div>

            {/* Step 3 */}
            <div>
              <div className="flex items-center gap-2 mb-2">
                <span className="flex items-center justify-center w-5 h-5 rounded-full bg-highlight/15 text-highlight text-[11px] font-semibold font-sans">
                  3
                </span>
                <span className="text-sm font-medium text-foreground">
                  Download
                </span>
              </div>
              <CodeBlock>{isEgo
                ? `verlet ego download --category "${exampleTask ?? "Kitchen"}"`
                : `verlet teleop download --task "${exampleTask ?? "pick-and-place"}"`
              }</CodeBlock>
              {isEgo ? (
                <p className="text-xs text-muted-foreground mt-1.5 ml-7">
                  Downloads one category. Omit{" "}
                  <code className="text-[12px] font-mono bg-white/[0.04] px-1.5 py-0.5 rounded">--category</code>{" "}
                  to download everything, or see what&apos;s available with{" "}
                  <code className="text-[12px] font-mono bg-white/[0.04] px-1.5 py-0.5 rounded">verlet ego list</code>.
                </p>
              ) : (
                <p className="text-xs text-muted-foreground mt-1.5 ml-7">
                  Downloads one task in LeRobot v2.1 format. Omit{" "}
                  <code className="text-[12px] font-mono bg-white/[0.04] px-1.5 py-0.5 rounded">--task</code>{" "}
                  to download everything, or see what&apos;s available with{" "}
                  <code className="text-[12px] font-mono bg-white/[0.04] px-1.5 py-0.5 rounded">verlet teleop list</code>.
                </p>
              )}
            </div>

            {/* License */}
            <LicenseNotice />

            {/* Extras */}
            <div className="mt-1 pt-3 border-t border-separator">
              {isEgo ? (
                <p className="text-xs text-muted-foreground">
                  Each segment includes <code className="font-mono bg-white/[0.04] px-1 py-0.5 rounded text-[11px]">segment.egorec</code>,{" "}
                  <code className="font-mono bg-white/[0.04] px-1 py-0.5 rounded text-[11px]">hands.npz</code>,{" "}
                  <code className="font-mono bg-white/[0.04] px-1 py-0.5 rounded text-[11px]">overlay.mp4</code>,{" "}
                  <code className="font-mono bg-white/[0.04] px-1 py-0.5 rounded text-[11px]">recording.rrd</code>, and{" "}
                  <code className="font-mono bg-white/[0.04] px-1 py-0.5 rounded text-[11px]">egodex/*.hdf5</code>.
                  Use <code className="font-mono bg-white/[0.04] px-1 py-0.5 rounded text-[11px]">--include</code> / <code className="font-mono bg-white/[0.04] px-1 py-0.5 rounded text-[11px]">--exclude</code> to pick specific file types. Run{" "}
                  <code className="font-mono bg-white/[0.04] px-1 py-0.5 rounded text-[11px]">verlet ego download --help</code> for all options.
                </p>
              ) : (
                <p className="text-xs text-muted-foreground">
                  Each dataset is a full LeRobot v2.1 directory:{" "}
                  <code className="font-mono bg-white/[0.04] px-1 py-0.5 rounded text-[11px]">meta/</code> (info.json, episodes.jsonl),{" "}
                  <code className="font-mono bg-white/[0.04] px-1 py-0.5 rounded text-[11px]">data/</code> (parquet),{" "}
                  <code className="font-mono bg-white/[0.04] px-1 py-0.5 rounded text-[11px]">videos/</code> (multi-camera MP4s).
                  Run <code className="font-mono bg-white/[0.04] px-1 py-0.5 rounded text-[11px]">verlet teleop download --help</code> for all options.
                </p>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
