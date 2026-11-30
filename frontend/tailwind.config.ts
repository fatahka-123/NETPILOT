import type { Config } from "tailwindcss";

export default {
  darkMode: "class",
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        navy: { 50: "rgb(var(--navy-50) / <alpha-value>)", 100: "rgb(var(--navy-100) / <alpha-value>)", 200: "rgb(var(--navy-200) / <alpha-value>)", 300: "rgb(var(--navy-300) / <alpha-value>)", 400: "rgb(var(--navy-400) / <alpha-value>)", 500: "rgb(var(--navy-500) / <alpha-value>)", 600: "rgb(var(--navy-600) / <alpha-value>)", 700: "rgb(var(--navy-700) / <alpha-value>)", 800: "rgb(var(--navy-800) / <alpha-value>)", 900: "rgb(var(--navy-900) / <alpha-value>)", 950: "rgb(var(--navy-950) / <alpha-value>)" },
        electric: { 50: "rgb(var(--electric-50) / <alpha-value>)", 100: "rgb(var(--electric-100) / <alpha-value>)", 200: "rgb(var(--electric-200) / <alpha-value>)", 300: "rgb(var(--electric-300) / <alpha-value>)", 400: "rgb(var(--electric-400) / <alpha-value>)", 500: "rgb(var(--electric-500) / <alpha-value>)", 600: "rgb(var(--electric-600) / <alpha-value>)", 700: "rgb(var(--electric-700) / <alpha-value>)", 800: "rgb(var(--electric-800) / <alpha-value>)", 900: "rgb(var(--electric-900) / <alpha-value>)" },
        charcoal: { 800: "rgb(var(--charcoal-800) / <alpha-value>)", 900: "rgb(var(--charcoal-900) / <alpha-value>)" },
      },
      fontFamily: { sans: ["var(--font-sans)", "system-ui", "sans-serif"], display: ["var(--font-display)", "system-ui", "sans-serif"] },
      boxShadow: { card: "0 1px 2px rgb(var(--navy-800) / .06), 0 8px 24px -12px rgb(var(--navy-800) / .18)" },
    },
  },
  plugins: [],
} satisfies Config;
