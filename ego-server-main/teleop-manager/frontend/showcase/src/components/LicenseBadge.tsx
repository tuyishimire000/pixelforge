import Link from "next/link";

const LICENSE_URL = "https://creativecommons.org/licenses/by-nc-sa/4.0/";

/** Compact CC BY-NC-SA 4.0 badge for the sidebar footer. */
export function LicenseBadge() {
  return (
    <div className="px-4 py-3 border-t border-border">
      <Link
        href={LICENSE_URL}
        target="_blank"
        rel="noopener noreferrer"
        className="flex items-center gap-2 group"
      >
        <CCIcon className="w-4 h-4 flex-shrink-0 text-muted-foreground group-hover:text-foreground transition-colors" />
        <span className="text-[10px] leading-tight text-muted-foreground group-hover:text-foreground transition-colors">
          CC BY-NC-SA 4.0
        </span>
      </Link>
    </div>
  );
}

/** Expanded license notice shown in the download panel. */
export function LicenseNotice() {
  return (
    <div className="flex gap-3 p-3 rounded-lg bg-white/[0.03] border border-border">
      <CCIcon className="w-5 h-5 flex-shrink-0 text-muted-foreground mt-0.5" />
      <div className="text-xs text-muted-foreground leading-relaxed">
        <p>
          This data is licensed under{" "}
          <Link
            href={LICENSE_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="text-highlight hover:underline"
          >
            CC BY-NC-SA 4.0
          </Link>
          .
        </p>
        <ul className="mt-1.5 list-disc list-inside space-y-0.5">
          <li>Commercial use is not permitted.</li>
          <li>Derivatives must use the same license.</li>
          <li>
            Academic work must cite:{" "}
            <span className="text-foreground font-mono text-[11px]">
              Verlet Robotics, verlet.ai
            </span>
          </li>
        </ul>
      </div>
    </div>
  );
}

function CCIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 20 20"
      fill="none"
      className={className}
      aria-label="Creative Commons"
    >
      <circle cx="10" cy="10" r="9" stroke="currentColor" strokeWidth="1.3" />
      <text
        x="10"
        y="13.5"
        textAnchor="middle"
        fill="currentColor"
        fontSize="9"
        fontWeight="600"
        fontFamily="sans-serif"
      >
        CC
      </text>
    </svg>
  );
}
