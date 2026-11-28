import "./globals.css";
import "katex/dist/katex.min.css";

export const metadata = {
  title: "Department AI Platform",
  description: "Локальная AI-платформа кафедры",
};

export default function RootLayout({ children }) {
  return (
    <html lang="ru">
      <body>{children}</body>
    </html>
  );
}
