/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./app/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        primary: "#1F3864",
        accent: "#2E75B6",
        high: "#E24B4A",
        low: "#1D9E75",
      },
    },
  },
  plugins: [],
};
