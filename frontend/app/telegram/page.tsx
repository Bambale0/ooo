import type { Metadata } from "next";
import OpeningGate from "../../components/OpeningGate";
import "./studio.css";

export const metadata: Metadata = { title: "Нейроныч — API Studio в Telegram" };

export default function TelegramStudio() {
  return <OpeningGate />;
}
