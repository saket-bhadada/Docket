/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        court: {
          bg: "#060608",
          panel: "#0d0e12",
          elevated: "#13141a",
          border: "rgba(255, 255, 255, 0.08)",
          prosecution: "#ef4444",
          defence: "#10b981",
          gold: "#f59e0b",
        },
      },
      fontFamily: {
        sans: ['"Inter"', "system-ui", "-apple-system", "sans-serif"],
        display: ['"Inter"', "system-ui", "-apple-system", "sans-serif"],
        serif: ['"Instrument Serif"', "Georgia", "serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "SFMono-Regular", "monospace"],
      },
      boxShadow: {
        "glass-card": "0 8px 32px rgba(0, 0, 0, 0.35)",
        "white-glow": "0 0 20px rgba(255, 255, 255, 0.12)",
        "crimson-glow": "0 0 24px rgba(239, 68, 68, 0.2)",
        "emerald-glow": "0 0 20px rgba(16, 185, 129, 0.18)",
        "amber-glow": "0 0 20px rgba(245, 158, 11, 0.18)",
      },
    },
  },
  plugins: [],
};
