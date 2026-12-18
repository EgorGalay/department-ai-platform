import { useState } from "react";

const labels = { ok: "В порядке", warning: "Проверить", error: "Ошибка" };

export default function Diagnostics({ membership, api, tokenKey }) {
  const [checks, setChecks] = useState([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function check() {
    setBusy(true);
    setChecks([]);
    setError("");
    try {
      const response = await fetch(
        `${api}/api/v1/administration/${membership.organization_id}/diagnostics`,
        { headers: { Authorization: `Bearer ${sessionStorage.getItem(tokenKey)}` } },
      );
      if (response.status === 401) return setError("Войдите в аккаунт заново.");
      if (response.status === 403) return setError("Нужны права администратора.");
      if (!response.ok) throw new Error();
      setChecks(await response.json());
    } catch {
      setError("Диагностика недоступна. Проверьте подключение к платформе.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="knowledge-panel diagnostics" aria-label="Диагностика">
      <h2>Состояние сервисов</h2>
      <p>Проверка установленных моделей и индекса базы знаний без генерации ответа.</p>
      <button className="secondary-button" type="button" disabled={busy} onClick={check}>
        {busy ? "Проверяем…" : "Проверить сервисы"}
      </button>
      {error && <p className="error-message" role="alert">{error}</p>}
      <div aria-live="polite">
        {checks.map((item) => (
          <div key={item.name} className="service-check">
            <strong>{item.name}</strong>
            <span data-status={item.status}>{labels[item.status]}</span>
            <div>{item.detail}</div>
          </div>
        ))}
      </div>
    </section>
  );
}
