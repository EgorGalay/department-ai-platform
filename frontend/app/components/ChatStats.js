import { useState } from "react";

function timing(values) {
  return values ? `${values.p50} / ${values.p95} мс` : "нет замеров";
}

function Summary({ title, stats }) {
  const { requests, outcomes } = stats;
  return (
    <div className="service-check">
      <strong>{title}</strong>
      <div>Запросов: {requests} · Успешно: {outcomes.ok || 0}</div>
      {requests > 0 && <>
        <div>Без совпадений: {outcomes.no_match || 0} · Лимит ответа: {outcomes.limited || 0}</div>
        <div>Ошибки: {outcomes.error || 0} · Обрывы: {outcomes.interrupted || 0}</div>
        <div>До первого текста: {timing(stats.first_text_ms)}</div>
        <div>Весь ответ: {timing(stats.duration_ms)}</div>
      </>}
    </div>
  );
}

export default function ChatStats({ organization, api, tokenKey }) {
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function refresh() {
    setBusy(true);
    setError("");
    setReport(null);
    try {
      const response = await fetch(`${api}/api/v1/administration/${organization}/chat-stats`, {
        headers: { Authorization: `Bearer ${sessionStorage.getItem(tokenKey)}` },
      });
      if (!response.ok) throw new Error();
      setReport(await response.json());
    } catch {
      setError("Не удалось получить статистику. Проверьте подключение и права доступа.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="knowledge-panel diagnostics" aria-label="Статистика чата">
      <h2>Чат за последний час</h2>
      <p>Данные организации из последних 10 000 запросов чата текущего процесса.
        После перезапуска счётчики обнуляются.</p>
      <button className="secondary-button" type="button" disabled={busy} onClick={refresh}>
        {busy ? "Загрузка…" : "Обновить статистику"}
      </button>
      {error && <p role="alert" className="error-message">{error}</p>}
      <div aria-live="polite">
        {report && <>
          <Summary title="Только документы" stats={report.documents} />
          <Summary title="Документы и Qwen" stats={report.combined} />
          <p>Время указано для ответов с текстом. Первое число — медиана, второе — 95-й процентиль.</p>
        </>}
      </div>
    </section>
  );
}
