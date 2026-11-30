import type { Config } from "tailwindcss";

export default {
  darkMode: "class",
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        navy: { 50: "#EEF3FB", 100: "#D6E1F5", 200: "#A9BFE8", 300: "#7096D4", 400: "#3E6CBA", 500: "#1E4A9A", 600: "#163A7C", 700: "#102C61", 800: "#0B1F4D", 900: "#071533", 950: "#040D21" },
        electric: { 50: "#EAF3FF", 100: "#CFE3FF", 200: "#9FC7FF", 300: "#66A6FF", 400: "#3B8CFF", 500: "#1E7BFF", 600: "#0F62DB", 700: "#0C4DAD", 800: "#0B3F8A", 900: "#0A336E" },
        charcoal: { 800: "#1A2233", 900: "#111827" },
      },
      fontFamily: { sans: ["var(--font-sans)", "system-ui", "sans-serif"], display: ["var(--font-display)", "system-ui", "sans-serif"] },
      boxShadow: { card: "0 1px 2px rgba(11,31,77,.06), 0 8px 24px -12px rgba(11,31,77,.18)" },
    },
  },
  plugins: [],
} satisfies Config;
