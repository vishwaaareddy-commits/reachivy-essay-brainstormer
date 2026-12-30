import type { Config } from "tailwindcss";

// ReachIvy brand: forest green, rich gold and heritage red on warm ivory (from the ReachIvy logo and emblem).
// Token names are kept from the earlier design so every component picks up the brand without logic changes:
// brand = forest green (primary), violet = gold (highlights, "Ivy's reading"), warn = heritage red ("To clarify", errors).
export default {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        paper: "#FAF7EF",   // warm ivory page
        cream: "#FFFDF7",   // card background
        mist: "#F4EFE2",    // quiet fills
        line: "#E5DCC6",    // warm hairlines
        ink: "#252820",     // charcoal text
        muted: "#6F6A5D",   // warm grey
        deep: "#123D2B",    // forest green, used for headings and dark panels
        night: "#0C2B1E",
        brand: { DEFAULT: "#123D2B", dark: "#0C2B1E", soft: "#E9F0EA" },
        gold: { DEFAULT: "#C99424", dark: "#9E7215", soft: "#F7EDD3" },
        violet: { DEFAULT: "#A87A17", soft: "#F7EDD3" },  // legacy name: gold text on cream (AA contrast)
        crimson: { DEFAULT: "#A82020", soft: "#F8E7E3" },
        lav: "#EAF0E7",                                    // legacy name: pale sage tile
        ok: { DEFAULT: "#2E6B47", soft: "#E8F1EA" },       // the student's own words
        warn: { DEFAULT: "#9C2B22", soft: "#F8E8E3" },     // needs clarification, errors
      },
      fontFamily: {
        serif: ["var(--font-serif)", "Georgia", "serif"],
        sans: ["var(--font-sans)", "system-ui", "sans-serif"],
        script: ["var(--font-script)", "cursive"],
      },
      maxWidth: { shell: "1320px" },
      boxShadow: {
        card: "0 1px 2px rgba(37,40,32,.05), 0 10px 28px -20px rgba(37,40,32,.22)",
        soft: "0 1px 2px rgba(37,40,32,.06)",
        lift: "0 1px 2px rgba(18,61,43,.12), 0 8px 20px -14px rgba(18,61,43,.45)",
        glow: "0 1px 2px rgba(37,40,32,.05), 0 18px 40px -26px rgba(37,40,32,.35)", // legacy name: a calm raised card
        inset: "inset 0 1px 0 rgba(255,255,255,.12)",
      },
      keyframes: {
        rise: { from: { opacity: "0", transform: "translateY(8px)" }, to: { opacity: "1", transform: "none" } },
        breathe: { "0%,100%": { transform: "scale(1)", opacity: ".45" }, "50%": { transform: "scale(1.1)", opacity: ".15" } },
        wave: { "0%,100%": { transform: "scaleY(.3)" }, "50%": { transform: "scaleY(1)" } },
        ring: { "0%": { transform: "scale(.9)", opacity: ".45" }, "100%": { transform: "scale(1.35)", opacity: "0" } },
        shimmer: { from: { backgroundPosition: "200% 0" }, to: { backgroundPosition: "-200% 0" } },
      },
      animation: {
        rise: "rise .45s cubic-bezier(.2,.7,.2,1) both", breathe: "breathe 2.4s ease-in-out infinite", wave: "wave 1s ease-in-out infinite",
        ring: "ring 2.6s cubic-bezier(.2,.6,.3,1) infinite", shimmer: "shimmer 2.4s linear infinite",
      },
    },
  },
  plugins: [],
} satisfies Config;
