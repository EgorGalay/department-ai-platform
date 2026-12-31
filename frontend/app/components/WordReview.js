const sections = { introduction: "введение", conclusion: "заключение", references: "список источников" };

function numbers(items) {
  return items.slice(0, 12).join(", ") + (items.length > 12 ? "…" : "");
}

export default function WordReview({ review }) {
  const { layout, missing, headings } = review;
  return (
    <section className="word-review" role="status" aria-label="Проверка Word">
      <h3>Проверка завершена. Файл не изменён.</h3>
      <p>Заголовков найдено {headings}, разделов Word — {layout.sections},
        ручных разрывов страниц — {layout.page_breaks}.</p>
      {missing.length > 0 && <p>Не найдены названия разделов — {missing.map((key) => sections[key]).join(", ")}.</p>}
      {layout.cover?.length > 0 && <p>Будет восстановлен шрифт титульного листа платформы.</p>}
      {layout.body_found ? (
        <>
          <p>Проверено обычных абзацев — {layout.checked}. При оформлении изменится {layout.candidates.length}.</p>
          {layout.candidates.length > 0 && <p>Абзацы для исправления шрифта — {numbers(layout.candidates)}.</p>}
          {layout.mixed.length > 0 && <p>Смешанные шрифты или размеры оставлены для ручной проверки в абзацах {numbers(layout.mixed)}.</p>}
          <small>Нумерация идёт от начала документа, включая пустые абзацы и исключая ячейки таблиц.
            Автоматические переносы страниц проверьте в Word.</small>
        </>
      ) : <p>Не удалось определить начало основной части. Добавьте отдельный заголовок «Введение» или «Глава 1».</p>}
    </section>
  );
}
