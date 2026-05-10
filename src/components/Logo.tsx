import React from "react";

interface LogoProps {
  className?: string;
  width?: number;
  height?: number;
}

const Logo: React.FC<LogoProps> = ({ className, width = 180, height = 45 }) => {
  return (
    <svg 
      width={width} 
      height={height} 
      viewBox="0 0 360 90" 
      fill="none" 
      xmlns="http://www.w3.org/2000/svg"
      className={className}
    >
      {/* Icon */}
      <g transform="translate(10, 20)">
        <rect x="0" y="0" width="12" height="12" fill="#00C2A8"/>
        <rect x="14" y="0" width="12" height="12" fill="#00C2A8" opacity="0.8"/>
        <rect x="0" y="14" width="12" height="12" fill="#00C2A8" opacity="0.8"/>
        <polygon points="28,10 36,6 34,14 40,12 32,22 34,14 28,16" fill="#00C2A8"/>
      </g>

      {/* Custom Text */}
      <g transform="translate(70,55)" fill="none" stroke="none">
        
        {/* P */}
        <path d="M0 0 V-28 H14 Q22 -28 22 -20 Q22 -12 14 -12 H0 Z M0 -16 H12 Q16 -16 16 -20 Q16 -24 12 -24 H0 Z" fill="currentColor"/>
        
        {/* I */}
        <rect x="28" y="-28" width="4" height="28" fill="currentColor"/>
        
        {/* X */}
        <path d="M40 -28 L48 -14 L40 0 H46 L52 -10 L58 0 H64 L56 -14 L64 -28 H58 L52 -18 L46 -28 Z" fill="currentColor"/>
        
        {/* E (custom middle bar shorter) */}
        <path d="M72 -28 V0 H94 V-6 H78 V-12 H90 V-18 H78 V-22 H94 V-28 Z" fill="currentColor"/>
        
        {/* L */}
        <path d="M102 -28 V0 H122 V-6 H108 V-28 Z" fill="currentColor"/>
        
        {/* F */}
        <path d="M130 -28 V0 H136 V-12 H148 V-18 H136 V-22 H150 V-28 Z" fill="#00C2A8"/>
        
        {/* O (custom cut/pixel notch) */}
        <path d="M158 -14 Q158 -28 172 -28 Q186 -28 186 -14 Q186 0 172 0 Q158 0 158 -14 Z M164 -14 Q164 -4 172 -4 Q180 -4 180 -14 Q180 -24 172 -24 Q164 -24 164 -14 Z M176 -28 L182 -28 L182 -22 L176 -22 Z" fill="#00C2A8"/>
        
        {/* R */}
        <path d="M194 0 V-28 H208 Q218 -28 218 -20 Q218 -14 212 -12 L220 0 H212 L206 -10 H200 V0 Z M200 -16 H206 Q212 -16 212 -20 Q212 -24 206 -24 H200 Z" fill="#00C2A8"/>
        
        {/* G (sharper style) */}
        <path d="M228 -14 Q228 -28 242 -28 Q252 -28 256 -20 L250 -18 Q248 -24 242 -24 Q234 -24 234 -14 Q234 -4 242 -4 Q248 -4 250 -10 H242 V-14 H256 V0 H250 V-6 Q246 0 238 0 Q228 0 228 -14 Z" fill="#00C2A8"/>
        
        {/* E */}
        <path d="M264 -28 V0 H286 V-6 H270 V-12 H282 V-18 H270 V-22 H286 V-28 Z" fill="#00C2A8"/>

      </g>
    </svg>
  );
};

export default Logo;
