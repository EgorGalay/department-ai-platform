import { comparePassages } from "../comparison.mjs";
import { useState } from "react";

export default function Workshop({ documents, organizationId, api, tokenKey }) {
  const [compare, setCompare] = useState(false);
  const [first, setFirst] = useState(documents[0]?.id);
  const [second, setSecond] = useState(documents[1]?.id);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  function reset() {
    setResult(null);
    setError("");
  }

  async function submit(event) {
    event.preventDefault();
    const topic = new FormData(event.currentTarget).get("topic").trim();
    reset();
    if (!topic) return setError("Введите тему.");
    setBusy(true);
    const path = compare ? `research/${organizationId}/compare` : `education/${organizationId}/cards`;
    try {
      const response = await fetch(`${api}/api/v1/${path}`, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${sessionStorage.getItem(tokenKey)}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ topic, document_id: first, second_document_id: compare ? second : undefined }),
      });
      const data = await response.json();
      if (!response.ok) {
        setError(typeof data.detail === "string" ? data.detail : "Проверьте выбранные материалы.");
        return;
      }
      setResult(data);
    } catch {
      setError("Не удалось выполнить поиск. Повторите попытку.");
    } finally {
      setBusy(false);
    }
  }

  function title(id) {
    const doc = documents.find((item) => item.id === id);
    return `${doc.subject} · ${doc.filename}`;
  }

  if (!documents.length) return <p>Для практикума нужны материалы в базе знаний.</p>;
  return (
    <section className="knowledge-panel workshop">
      <form onSubmit={submit} onChange={reset}>
        <fieldset disabled={busy}>
          <label>Задача
            <select value={compare ? "compare" : "cards"} onChange={(e) => setCompare(e.target.value === "compare")}>
              <option value="cards">Самопроверка по определениям</option>
              <option value="compare" disabled={documents.length < 2}>Сравнение двух документов</option>
            </select>
          </label>
          <label>Тема
            <input name="topic" required maxLength={300} placeholder="Например, свободный вектор" />
          </label>
          <div className="workshop-columns">
            <label>Материал
              <select value={first} onChange={(e) => {
                if (e.target.value === second) setSecond(first);
                setFirst(e.target.value);
              }}>
                {documents.map((doc) => <option value={doc.id} key={doc.id}>{title(doc.id)}</option>)}
              </select>
            </label>
            {compare && <label>Сопоставить с
              <select value={second} onChange={(e) => setSecond(e.target.value)}>
                {documents.filter((doc) => doc.id !== first).map((doc) =>
                  <option value={doc.id} key={doc.id}>{title(doc.id)}</option>)}
              </select>
            </label>}
          </div>
          <button className="primary-button" type="submit">
            {busy ? "Ищем фрагменты…" : compare ? "Сравнить цитаты" : "Создать карточки"}
          </button>
        </fieldset>
      </form>
      {error && <p role="alert" className="error-message">{error}</p>}
      {result && !compare && (
        <div>
          {!result.length && <p role="status">По теме нет явных определений. Попробуйте другой запрос или материал.</p>}
          {result.map((card, index) => (
            <article key={index}>
              <small>{title(first)} · фрагмент {card.chunk_index}</small>
              <p>{card.question}</p>
              <details><summary>Проверить себя</summary><p>{card.answer}</p></details>
            </article>
          ))}
        </div>
      )}
      {result && compare && (
        <>
        <p role="status"><strong>Сравнение цитат. </strong>{comparePassages(result)}</p>
        <div className="workshop-columns">
          {result.map((items, column) => (
            <div key={column}>
              <h3>{title(column ? second : first)}</h3>
              {!items.length && <p>Подходящих фрагментов нет.</p>}
              {items.map((item) => (
                <article key={item.chunk_index}>
                  <small>Фрагмент {item.chunk_index}</small>
                  <p>{item.text}</p>
                </article>
              ))}
            </div>
          ))}
        </div>
        </>
      )}
    </section>
  );
}
