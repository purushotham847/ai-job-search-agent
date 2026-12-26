import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./app/**/*.{ts,tsx}",
    "./components/**/*.{ts,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        canvas: "#0b1120",
        surface: "#111827",
        panel: "#1e293b",
      },
    },
  },
  plugins: [],
};

export default config;
