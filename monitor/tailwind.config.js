/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        navy: { 950: '#070C18', 900: '#0A1020', 800: '#111A2E', 700: '#1A2640', 600: '#26355A' },
        emerald: { 300: '#6EE7B7', 400: '#34D399', 500: '#10B981', 600: '#059669' },
        gold: { 300: '#F9DD8C', 400: '#F5C451', 500: '#E0A92A' },
      },
      fontFamily: { sans: ['system-ui', '-apple-system', '"Hiragino Sans"', '"Noto Sans JP"', 'sans-serif'] },
    },
  },
  plugins: [],
}
