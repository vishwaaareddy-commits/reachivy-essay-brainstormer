import type { Config } from "tailwindcss";
export default {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        paper: "#FFFFFF", card: "#FFFFFF", line: "#E4E8F3", ink: "#1D2236", muted: "#6B7285",
        pine: { DEFAULT: "#2F5BEA", dark: "#2448C4", soft: "#EDF2FF" },   // ivy blue
        clay: { DEFAULT: "#F0663A", soft: "#FFF2EC" },                    // instructions orange
        bubble: "#EEF1FD", violet: "#8A3FFC", cyan: "#10C7C0",
      },
      fontFamily: { serif: ["var(--font-serif)", "Georgia", "serif"], sans: ["var(--font-sans)", "system-ui", "sans-serif"] },
      boxShadow: { card: "0 1px 2px rgba(30,40,90,.04), 0 8px 30px rgba(30,40,90,.06)" },
    },
  },
  plugins: [],
} satisfies Config;
