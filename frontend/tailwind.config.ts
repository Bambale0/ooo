import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        cult: {
          black: "#0A0A0A", panel: "#121212",
          border: "rgba(255,255,255,0.08)",
          text: "#F7F7F8", muted: "#888888",
        },
        acid: "#CCFF00",
      },
      fontFamily: {
        serif: ["Playfair Display Variable", "Georgia", "serif"],
        mono: ["JetBrains Mono Variable", "monospace"],
        sans: ["Inter Variable", "system-ui", "sans-serif"],
      },
      boxShadow: {
        glossy: "0 30px 80px rgba(0,0,0,.4), inset 0 1px 0 rgba(255,255,255,.04)",
      },
      letterSpacing: { editorial: "-.055em" },
    },
  },
  plugins: [],
};
export default config;
