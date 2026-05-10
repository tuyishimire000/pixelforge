import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { relativeTime, fullDate } from "@/lib/format";

interface TimeAgoProps {
  date: string | null | undefined;
  className?: string;
}

export function TimeAgo({ date, className }: TimeAgoProps) {
  if (!date) return <span className={className}>—</span>;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className={className}>{relativeTime(date)}</span>
      </TooltipTrigger>
      <TooltipContent>
        <p>{fullDate(date)}</p>
      </TooltipContent>
    </Tooltip>
  );
}
