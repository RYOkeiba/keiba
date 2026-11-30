/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        navy: "#0B1120",
        surface: {
          DEFAULT: "#111827",
          light: "#1E293B",
        },
        emerald: "#10B981",
        gold: "#F59E0B",
        coral: "#F43F5E",
      },
      boxShadow: {
        card: "0 1px 0 0 rgba(255,255,255,0.08) inset, 0 8px 24px -8px rgba(0,0,0,0.6)",
      },
    },
  },
  plugins: [],
};
