import ReactMarkdown from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkMath from "remark-math";
import { excerpt } from "../excerpt.mjs";

export default function MessageBody({ item, question }) {
  const quotes = item.answer_mode === "documents" && item.sources?.length > 0 &&
    item.sources.every((source) => source.text);
  return (
    <>
      {!quotes && <div className="markdown-content">
        <ReactMarkdown remarkPlugins={[remarkMath]} disallowedElements={["img"]}
          rehypePlugins={[[rehypeKatex, { throwOnError: false }]]}>
          {item.content}
        </ReactMarkdown>
      </div>}
      {item.sources?.length > 0 && (
        <ul className={quotes ? "message-sources citations" : "message-sources"}>
          {item.sources.map((source, index) => {
            const preview = quotes ? excerpt(source.text, question) : null;
            const title = `${source.filename}, фрагмент ${source.chunk_index}`;
            return (
              <li key={index}>
                {quotes && <>
                  <blockquote>{preview}</blockquote>
                  <div className="citation-name">{source.subject && `${source.subject} · `}{title}</div>
                </>}
                {(!quotes || preview !== source.text) && <details>
                  <summary>{quotes ? "Весь фрагмент" : title}</summary>
                  {!quotes && source.subject && <p className="source-subject">Предмет: {source.subject}</p>}
                  <p className="source-excerpt">{source.text || "Текст фрагмента не сохранён для этого ответа."}</p>
                </details>}
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}
