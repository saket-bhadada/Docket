import React, { useEffect, useRef } from "react";

const RIBBON_PARTICLE_COUNT = 1750;
const DUST_PARTICLE_COUNT = 190;

function createParticles() {
  const ribbon = [];
  const strands = 5;

  for (let i = 0; i < RIBBON_PARTICLE_COUNT; i += 1) {
    const strand = i % strands;
    const u = (i / RIBBON_PARTICLE_COUNT + (strand * 0.0037)) % 1;
    // Approximate Gaussian spread across the ribbon width
    const g =
      (Math.random() + Math.random() + Math.random()) / 3 - 0.5;
    ribbon.push({
      u,
      v: g * 2.0,
      strand,
      strandPhase: strand * 0.62,
      driftSpeed: 0.00018 + Math.random() * 0.00016,
      size: 0.65 + Math.random() * 0.95,
      baseAlpha: 0.16 + Math.random() * 0.44,
      twinkleOffset: Math.random() * Math.PI * 2,
    });
  }

  const dust = [];
  for (let j = 0; j < DUST_PARTICLE_COUNT; j += 1) {
    dust.push({
      x: Math.random(),
      y: Math.random(),
      vx: (Math.random() - 0.5) * 0.00008,
      vy: -0.00004 - Math.random() * 0.00009,
      r: 0.45 + Math.random() * 0.85,
      alpha: 0.05 + Math.random() * 0.2,
      phase: Math.random() * Math.PI * 2,
    });
  }

  return { ribbon, dust };
}

export default function ParticleWaveCanvas({ paused = false }) {
  const canvasRef = useRef(null);
  const particlesRef = useRef(null);

  if (!particlesRef.current) {
    particlesRef.current = createParticles();
  }

  useEffect(() => {
    if (paused) return undefined;
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const ctx = canvas.getContext("2d", { alpha: true });
    if (!ctx) return undefined;

    let width = 0;
    let height = 0;
    let dpr = 1;
    let rafId = null;
    let isHidden = typeof document !== "undefined" ? document.hidden : false;
    let startTs = performance.now();

    const resize = () => {
      const parent = canvas.parentElement;
      if (!parent) return;
      const rect = parent.getBoundingClientRect();
      width = Math.max(320, Math.floor(rect.width));
      height = Math.max(360, Math.floor(rect.height));
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    resize();

    const handleVisibility = () => {
      isHidden = document.hidden;
      if (!isHidden && rafId === null) {
        rafId = requestAnimationFrame(renderFrame);
      }
    };

    window.addEventListener("resize", resize);
    document.addEventListener("visibilitychange", handleVisibility);

    function renderFrame(now) {
      if (isHidden || paused) {
        rafId = null;
        return;
      }

      const t = (now - startTs) * 0.001;
      ctx.clearRect(0, 0, width, height);

      const { ribbon, dust } = particlesRef.current;

      // 1. Faint ambient obsidian starfield dust
      for (let i = 0; i < dust.length; i += 1) {
        const d = dust[i];
        d.x = (d.x + d.vx + 1) % 1;
        d.y = (d.y + d.vy + 1) % 1;
        const pulse = 0.7 + 0.3 * Math.sin(t * 0.9 + d.phase);
        const a = d.alpha * pulse;
        ctx.fillStyle = `rgba(255, 255, 255, ${a.toFixed(3)})`;
        ctx.beginPath();
        ctx.arc(d.x * width, d.y * height, d.r, 0, Math.PI * 2);
        ctx.fill();
      }

      // 2. Sculpted monochrome silver-white silk particle ribbon
      const centerY = height * 0.44;
      const ampPrimary = Math.min(height * 0.21, 150);
      const ribbonSpread = Math.min(height * 0.14, 96);

      for (let i = 0; i < ribbon.length; i += 1) {
        const p = ribbon[i];
        p.u = (p.u + p.driftSpeed) % 1;

        const u = p.u;
        const x = -width * 0.06 + u * (width * 1.12);

        // Layered harmonic wave + twist angle for 3D silk fold illusion
        const waveA = Math.sin(u * Math.PI * 2.35 - t * 0.38 + p.strandPhase * 0.35);
        const waveB = Math.cos(u * Math.PI * 1.3 + t * 0.24 - p.strandPhase * 0.2);
        const twist = Math.sin(u * Math.PI * 3.1 - t * 0.31 + p.strandPhase * 0.55);

        // Pseudo-depth z in [-1, 1] modulates particle scale and silver luminance
        const z = Math.cos(u * Math.PI * 2.7 - t * 0.29 + p.v * 1.8 + p.strandPhase * 0.4);
        const crossOffset = p.v * ribbonSpread * (0.38 + 0.62 * twist);

        const y =
          centerY +
          waveA * ampPrimary * 0.68 +
          waveB * ampPrimary * 0.34 +
          crossOffset;

        // Soft edge fade at horizontal boundaries
        const edgeFade = Math.sin(Math.min(1, Math.max(0, u)) * Math.PI);
        const depthLuminance = 0.52 + 0.48 * z;
        const foldGlow = 1 + 0.45 * Math.max(0, 1 - Math.abs(twist) * 2.2);
        const shimmer = 0.86 + 0.14 * Math.sin(t * 1.3 + p.twinkleOffset);

        const alpha = Math.min(
          0.72,
          p.baseAlpha * edgeFade * depthLuminance * foldGlow * shimmer
        );

        if (alpha > 0.015) {
          const radius = p.size * (0.72 + 0.42 * ((z + 1) * 0.5));
          ctx.fillStyle = `rgba(244, 244, 248, ${alpha.toFixed(3)})`;
          ctx.beginPath();
          ctx.arc(x, y, radius, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      rafId = requestAnimationFrame(renderFrame);
    }

    rafId = requestAnimationFrame(renderFrame);

    return () => {
      if (rafId !== null) {
        cancelAnimationFrame(rafId);
      }
      window.removeEventListener("resize", resize);
      document.removeEventListener("visibilitychange", handleVisibility);
    };
  }, [paused]);

  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute inset-0 overflow-hidden"
    >
      <canvas ref={canvasRef} className="h-full w-full opacity-95" />
      {/* Soft radial obsidian vignette preserving razor-sharp headline contrast */}
      <div
        className="absolute inset-0"
        style={{
          background:
            "radial-gradient(ellipse 72% 58% at 50% 44%, rgba(5,5,7,0.08) 0%, rgba(5,5,7,0.62) 64%, #050507 95%)",
        }}
      />
    </div>
  );
}
