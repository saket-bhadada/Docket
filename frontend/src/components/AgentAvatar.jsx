import React, { useState } from "react";
import {
  Flame,
  Globe,
  Scale,
  ScanSearch,
  Shield,
  Users,
} from "lucide-react";

const ROLE_CONFIG = {
  hero: {
    Icon: Scale,
    ringCls: "border-white/12 bg-[#0d0e12] text-zinc-200",
    iconCls: "text-zinc-200",
  },
  discovery: {
    Icon: Globe,
    ringCls: "border-white/12 bg-[#0d0e12] text-zinc-300",
    iconCls: "text-zinc-300",
  },
  prosecution: {
    Icon: Flame,
    ringCls: "border-red-500/30 bg-[#0d0e12] text-red-300",
    iconCls: "text-red-400",
  },
  defence: {
    Icon: Shield,
    ringCls: "border-emerald-500/30 bg-[#0d0e12] text-emerald-300",
    iconCls: "text-emerald-400",
  },
  bailiff: {
    Icon: ScanSearch,
    ringCls: "border-white/18 bg-[#0d0e12] text-zinc-100",
    iconCls: "text-zinc-200",
  },
  jury: {
    Icon: Users,
    ringCls: "border-white/18 bg-[#0d0e12] text-zinc-100",
    iconCls: "text-zinc-200",
  },
};

const SIZE_MAP = {
  xs: { box: "h-5 w-5", icon: "h-3 w-3" },
  sm: { box: "h-7 w-7", icon: "h-3.5 w-3.5" },
  md: { box: "h-9 w-9", icon: "h-4 w-4" },
  lg: { box: "h-12 w-12", icon: "h-5 w-5" },
};

/**
 * Monochrome circular emblem badge with optional custom `src` and automatic
 * `onError` fallback to clean `lucide-react` icons (zero broken images or 404s).
 */
export default function AgentAvatar({
  role = "bailiff",
  src = null,
  size = "md",
  className = "",
}) {
  const [imgFailed, setImgFailed] = useState(false);
  const cfg = ROLE_CONFIG[role] || ROLE_CONFIG.bailiff;
  const dims = SIZE_MAP[size] || SIZE_MAP.md;
  const FallbackIcon = cfg.Icon;
  const showImage = Boolean(src) && !imgFailed;

  return (
    <span
      className={`relative inline-flex shrink-0 items-center justify-center overflow-hidden rounded-full border ${dims.box} ${cfg.ringCls} ${className}`}
      aria-hidden="true"
    >
      {showImage ? (
        <img
          src={src}
          alt=""
          loading="lazy"
          onError={() => setImgFailed(true)}
          className="h-full w-full object-cover"
        />
      ) : (
        <FallbackIcon className={`${dims.icon} ${cfg.iconCls}`} />
      )}
    </span>
  );
}
