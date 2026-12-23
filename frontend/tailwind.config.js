/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        court: {
          bg: "#090b10",
          panel: "#111520",
          elevated: "#161c2a",
          border: "#1f2636",
          prosecution: "#ef4444",
          defence: "#10b981",
          gold: "#f59e0b",
        },
      },
      fontFamily: {
        display: ['"Playfair Display"', "Georgia", "serif"],
        sans: ['"Inter"', "system-ui", "-apple-system", "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "SFMono-Regular", "monospace"],
      },
      boxShadow: {
        "crimson-glow": "0 0 28px rgba(239, 68, 68, 0.28)",
        "emerald-glow": "0 0 24px rgba(16, 185, 129, 0.22)",
        "amber-glow": "0 0 24px rgba(245, 158, 11, 0.22)",
      },
    },
  },
  plugins: [],
};
