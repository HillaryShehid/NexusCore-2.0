/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        ink: '#101216',
        panel: '#1e232c',
        card: '#1e232c',
        line: '#43463a',
        teal: '#ff9d5c',
        mint: '#ffcf9e',
        lime: '#d9f99d',
        orange: '#ffb27a',
        cyan: '#ffb27a',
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
