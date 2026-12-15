/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        ink: '#06090b',
        panel: '#0c1316',
        card: '#121b1f',
        line: '#1f2a2e',
        teal: '#5ff0d3',
        cyan: '#7fb6c4',
      },
      fontFamily: {
        sans: ['Inter', 'ui-sans-serif', 'system-ui', 'sans-serif'],
      },
    },
  },
  plugins: [],
}
