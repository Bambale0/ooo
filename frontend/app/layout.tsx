import type { Metadata } from "next";
import type { ReactNode } from "react";
import "@fontsource-variable/inter";
import "@fontsource-variable/playfair-display";
import "@fontsource-variable/jetbrains-mono";
import "lenis/dist/lenis.css";
import "./globals.css";
import SmoothScroll from "../components/SmoothScroll";
import CustomCursor from "../components/CustomCursor";

export const metadata: Metadata = {
  title: "Нейроныч — интеграция моделей",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ru">
      <body>
        <SmoothScroll>{children}<CustomCursor /></SmoothScroll>
        <noscript><a href="/cabinet?section=integration&ui=classic">Открыть обычный кабинет</a></noscript>
      </body>
    </html>
  );
}
