/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        ink: '#1b1a14',
        panel: '#1d3a35',
        card: '#1d3a35',
        line: '#43463a',
        teal: '#2aa797',
        mint: '#7ee8d0',
        lime: '#d9f99d',
        orange: '#ffb27a',
        cyan: '#3cc4b4',
        slate: {
          100: '#f1ebdf',
          200: '#e0d9cc',
          300: '#c9c2b3',
          400: '#aea898',
          500: '#969081',
          600: '#777264',
          700: '#575347',
          800: '#3b382f',
          900: '#27251f',
        },
      },
      fontFamily: {
        sans: ['Manrope', 'ui-sans-serif', 'system-ui', 'sans-serif'],
      },
    },
  },
  plugins: [],
}
