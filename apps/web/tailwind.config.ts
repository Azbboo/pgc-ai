import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      borderRadius: { card: "var(--card-radius)", subtle: "var(--subtle-radius)" },
      spacing: { desk: "var(--desk-gap)" },
      colors: {
        app: "rgb(var(--bg-app-rgb) / <alpha-value>)",
        rail: "rgb(var(--bg-rail-rgb) / <alpha-value>)",
        panel: "rgb(var(--bg-panel-rgb) / <alpha-value>)",
        subtle: "rgb(var(--bg-subtle-rgb) / <alpha-value>)",
        ink1: "rgb(var(--ink-1-rgb) / <alpha-value>)",
        ink2: "rgb(var(--ink-2-rgb) / <alpha-value>)",
        up: "rgb(var(--up-rgb) / <alpha-value>)",
        down: "rgb(var(--down-rgb) / <alpha-value>)",
        gold: "rgb(var(--gold-rgb) / <alpha-value>)",
        optic: "rgb(var(--optic-rgb) / <alpha-value>)",
        purpleWarn: "rgb(var(--purple-rgb) / <alpha-value>)",
        statusDanger: "rgb(var(--status-danger-rgb) / <alpha-value>)",
        statusSuccess: "rgb(var(--status-success-rgb) / <alpha-value>)",
      },
      fontFamily: {
        sans: [
          "var(--font-sans)",
          "'Plus Jakarta Sans'",
          "-apple-system",
          "'PingFang SC'",
          "'Microsoft YaHei'",
          "sans-serif",
        ],
        mono: ["var(--font-mono)", "'JetBrains Mono'", "monospace"],
      },
      borderColor: {
        hairline: "var(--line)",
        "line-strong": "var(--line-strong)",
      },
    },
  },
  plugins: [],
};

export default config;
