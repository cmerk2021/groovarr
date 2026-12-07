/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        base: { 950: "#0f1419", 900: "#151b23", 850: "#1a222c", 800: "#202a36", 700: "#2b3744", 600: "#3a4756" },
        accent: { DEFAULT: "#35c5a4", hover: "#2bb091", muted: "#1f4d43" },
      },
    },
  },
  plugins: [],
};
