import { Inter, Manrope } from "next/font/google";

// Marketing-only type: Manrope for display headings, Inter for text. The app UI
// keeps Geist (loaded in the root layout); code on the marketing pages reuses
// Geist Mono through --font-geist-mono. next/font self-hosts the files at build
// time, so there is no runtime request to Google.
export const manrope = Manrope({
  subsets: ["latin"],
  variable: "--font-manrope",
  display: "swap",
});

export const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
  display: "swap",
});
