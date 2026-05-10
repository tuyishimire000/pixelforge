/**
 * 3-2-1 countdown overlay before recording starts.
 *
 * Full-screen semi-transparent overlay with large countdown number.
 * Calls onComplete when countdown finishes.
 */

import { useEffect, useState } from "react";

interface RecordingCountdownProps {
  from?: number;
  onComplete: () => void;
}

export function RecordingCountdown({
  from = 3,
  onComplete,
}: RecordingCountdownProps) {
  const [count, setCount] = useState(from);

  useEffect(() => {
    if (count <= 0) {
      onComplete();
      return;
    }
    const timer = setTimeout(() => setCount(count - 1), 1000);
    return () => clearTimeout(timer);
  }, [count, onComplete]);

  if (count <= 0) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="text-center">
        <span
          key={count}
          className="inline-block text-[120px] font-mono font-bold text-white animate-[ping_0.5s_ease-out_1]"
          style={{ animationFillMode: "forwards" }}
        >
          {count}
        </span>
        <p className="text-white/70 text-lg mt-2">Get ready...</p>
      </div>
    </div>
  );
}
