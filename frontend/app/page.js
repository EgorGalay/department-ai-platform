"use client";

import { useEffect, useRef, useState } from "react";
import MessageBody from "./components/MessageBody";
import WordReview from "./components/WordReview";
import Members from "./components/Members";
import ChatStats from "./components/ChatStats";
import Diagnostics from "./components/Diagnostics";
import { isLecture, lectureSubject, uploadWithRetry } from "./lectureUpload.mjs";
import Workshop from "./components/Workshop";
import WorkspaceNavigation, { SECTIONS } from "./components/WorkspaceNavigation";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
const TOKEN_KEY = "department-ai-access-token";
function structureWarnings(response) {
  const report = response.headers.get("X-Formatting-Report") || "";
  const missing = report.match(/missing=([^;]*)/)?.[1]?.split(",").filter(Boolean) || [];
  const labels = { introduction: "введение", conclusion: "заключение", references: "список источников" };
  const headings = Number(report.match(/headings=(\d+)/)?.[1] || 0);
  const bodyWarning = missing.includes("introduction")
    ? headings
      ? " Проверьте, где начинается основной текст."
      : " Начало основного текста не определено: оформление абзацев сохранено. Добавьте заголовок «Введение» или главы."
    : "";
  return missing.length
    ? ` Не найдены названия разделов: ${missing.map((name) => labels[name] || name).join(", ")}. Проверьте структуру.${bodyWarning}`
    : " Найдены введение, заключение и список источников. Проверьте содержание разделов.";
}

export default function HomePage() {
  const [allowModelKnowledge, setAllowModelKnowledge] = useState(false);
  const messagesElement = useRef(null);
  const followLatest = useRef(true);
  const [showLatestButton, setShowLatestButton] = useState(false);
  const [copyStatus, setCopyStatus] = useState("");
  const [activeSection, setActiveSection] = useState("chat");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [profile, setProfile] = useState(null);
  const [joining, setJoining] = useState(false);
  const [activeOrganizationId, setActiveOrganizationId] = useState("");
  const [conversationId, setConversationId] = useState(null);
  const [conversations, setConversations] = useState([]);
  const [isLoadingHistory, setIsLoadingHistory] = useState(false);
  const [messages, setMessages] = useState([]);
  const [draft, setDraft] = useState("");
  const [chatError, setChatError] = useState("");
  const [isSending, setIsSending] = useState(false);
  const [documents, setDocuments] = useState([]);
  const [uploadSubject, setUploadSubject] = useState("");
  const [activeSubject, setActiveSubject] = useState("");
  const [documentError, setDocumentError] = useState("");
  const [uploadStatus, setUploadStatus] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [wordReview, setWordReview] = useState(null);
  const [isFormatting, setIsFormatting] = useState(false);
  const [formatStatus, setFormatStatus] = useState("");
  const [formatError, setFormatError] = useState("");
  const [isFormattingText, setIsFormattingText] = useState(false);
  const [rawTextStatus, setRawTextStatus] = useState("");
  const [rawTextError, setRawTextError] = useState("");
  const [error, setError] = useState("");
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    const token = sessionStorage.getItem(TOKEN_KEY);
    if (token) loadProfile(token).finally(() => setIsLoading(false));
    else setIsLoading(false);
  }, []);

  useEffect(() => {
    setDocuments([]);
    if (!activeOrganizationId || !profile) return;
    const controller = new AbortController();
    const token = sessionStorage.getItem(TOKEN_KEY);
    fetch(`${API_BASE_URL}/api/v1/knowledge/${activeOrganizationId}/documents`, {
      signal: controller.signal,
      headers: { Authorization: `Bearer ${token}` },
    })
      .then(async (response) => {
        if (!response.ok) throw new Error("Не удалось загрузить список материалов.");
        const nextDocuments = await response.json();
        if (controller.signal.aborted) return;
        setDocuments(nextDocuments);
        const nextSubjects = nextDocuments.map((document) => document.subject);
        setActiveSubject((current) =>
          nextSubjects.includes(current) ? current : nextSubjects[0] || "",
        );
      })
      .catch((requestError) => {
        if (!controller.signal.aborted) setDocumentError(requestError.message);
      });
    return () => controller.abort();
  }, [activeOrganizationId, profile]);

  useEffect(() => {
    if (!profile || !activeOrganizationId || isSending) return;
    let current = true;
    fetch(`${API_BASE_URL}/api/v1/ai/conversations?organization_id=${activeOrganizationId}`, {
      headers: { Authorization: `Bearer ${sessionStorage.getItem(TOKEN_KEY)}` },
    }).then(async (response) => {
      if (!response.ok) throw new Error("Не удалось загрузить диалоги.");
      const result = await response.json();
      if (current) setConversations(result);
    }).catch((error) => { if (current) setChatError(error.message); });
    return () => { current = false; };
  }, [profile, activeOrganizationId, isSending]);

  async function openConversation(id) {
    if (!id || isSending || isLoadingHistory) return;
    setIsLoadingHistory(true);
    setChatError("");
    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/ai/conversations/${id}/messages`, {
        headers: { Authorization: `Bearer ${sessionStorage.getItem(TOKEN_KEY)}` },
      });
      if (!response.ok) throw new Error("Не удалось открыть диалог.");
      const history = await response.json();
      followLatest.current = true;
      setShowLatestButton(false);
      setCopyStatus("");
      setMessages(history);
      setConversationId(id);
      setActiveSubject(conversations.find((item) => item.id === id)?.subject || "");
    } catch (error) {
      setChatError(error.message);
    } finally {
      setIsLoadingHistory(false);
    }
  }

  async function renameConversation() {
    if (!conversationId || isSending || isLoadingHistory) return;
    const existing = conversations.find((item) => item.id === conversationId);
    const title = window.prompt("Название диалога (до 120 символов)", existing?.title || "");
    if (title === null) return;
    if (!title.trim() || title.trim().length > 120) {
      setChatError("Название должно содержать от 1 до 120 символов.");
      return;
    }
    setIsLoadingHistory(true);
    setChatError("");
    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/ai/conversations/${conversationId}`, {
        method: "PATCH",
        headers: {
          Authorization: `Bearer ${sessionStorage.getItem(TOKEN_KEY)}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ title: title.trim() }),
      });
      if (!response.ok) throw new Error("Не удалось переименовать диалог.");
      const renamed = await response.json();
      setConversations((current) => current.map((item) => item.id === renamed.id ? renamed : item));
    } catch (error) {
      setChatError(error.message);
    } finally {
      setIsLoadingHistory(false);
    }
  }

  async function deleteConversation() {
    if (!conversationId || isSending || isLoadingHistory) return;
    if (!window.confirm("Удалить этот диалог вместе со всеми сообщениями?")) return;
    const deletedId = conversationId;
    setIsLoadingHistory(true);
    setChatError("");
    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/ai/conversations/${deletedId}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${sessionStorage.getItem(TOKEN_KEY)}` },
      });
      if (!response.ok) throw new Error("Не удалось удалить диалог.");
      setConversations((current) => current.filter((item) => item.id !== deletedId));
      startNewConversation();
    } catch (error) {
      setChatError(error.message);
    } finally {
      setIsLoadingHistory(false);
    }
  }

  useEffect(() => {
    const element = messagesElement.current;
    if (element && followLatest.current) element.scrollTop = element.scrollHeight;
  }, [messages, isSending, activeSection]);

  function scrollToLatest() {
    followLatest.current = true;
    setShowLatestButton(false);
    const element = messagesElement.current;
    if (element) element.scrollTop = element.scrollHeight;
  }

  async function copyAnswer(message) {
    const sources = (message.sources || []).map((source) =>
      `${source.filename}, фрагмент ${source.chunk_index}`,
    );
    const text = message.content + (sources.length && message.answer_mode !== "documents" ? `\n\nИсточники:\n${sources.join("\n")}` : "");
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      } else {
        // LAN HTTP does not expose Clipboard API in most browsers.
        const field = document.createElement("textarea");
        field.value = text;
        field.style.position = "fixed";
        field.style.opacity = "0";
        const previousFocus = document.activeElement;
        document.body.appendChild(field);
        field.select();
        try {
          if (!document.execCommand("copy")) throw new Error("copy failed");
        } finally {
          field.remove();
          previousFocus?.focus();
        }
      }
      setCopyStatus("Ответ и список источников скопированы.");
    } catch {
      setCopyStatus("Не удалось скопировать. Выделите текст ответа и нажмите Ctrl+C.");
    }
  }

  async function loadProfile(token) {
    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/auth/me`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!response.ok) throw new Error("Сессия завершилась. Войдите снова.");
      const nextProfile = await response.json();
      setProfile(nextProfile);
      setActiveOrganizationId(nextProfile.memberships[0]?.organization_id || "");
      setError("");
    } catch (requestError) {
      sessionStorage.removeItem(TOKEN_KEY);
      setProfile(null);
      setError(requestError.message || "Не удалось связаться с backend.");
    }
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setIsLoading(true);

    try {
      const form = event.currentTarget.elements;
      const endpoint = joining ? "accept-invitation" : "token";
      const response = await fetch(`${API_BASE_URL}/api/v1/auth/${endpoint}`, {
        method: "POST",
        headers: { "Content-Type": joining ? "application/json" : "application/x-www-form-urlencoded" },
        body: joining
          ? JSON.stringify({ email, password, code: form.code.value.trim(), full_name: form.full_name.value })
          : new URLSearchParams({ username: email, password }),
      });
      if (!response.ok) {
        if (!joining) throw new Error("Проверьте email и пароль.");
        const result = await response.json();
        throw new Error(typeof result.detail === "string" ? result.detail : "Проверьте поля приглашения.");
      }

      const { access_token: token } = await response.json();
      sessionStorage.setItem(TOKEN_KEY, token);
      setPassword("");
      await loadProfile(token);
    } catch (requestError) {
      setError(requestError.message || "Не удалось связаться с backend.");
    } finally {
      setIsLoading(false);
    }
  }

  function handleLogout() {
    sessionStorage.removeItem(TOKEN_KEY);
    window.location.reload();
  }

  function switchOrganization(id) {
    if (draft.trim() && !window.confirm("При смене организации черновик сообщения будет очищен. Продолжить?")) return;
    setActiveOrganizationId(id);
    setConversations([]);
    setDocuments([]);
    setDraft("");
    setUploadSubject("");
    setActiveSubject("");
    setDocumentError("");
    setUploadStatus("");
    startNewConversation();
  }

  function startNewConversation() {
    followLatest.current = true;
    setShowLatestButton(false);
    setCopyStatus("");
    setConversationId(null);
    setMessages([]);
    setChatError("");
  }

  async function sendMessage(event) {
    event.preventDefault();
    const message = draft.trim();
    if (!message || !activeOrganizationId || isSending || isLoadingHistory) return;

    const token = sessionStorage.getItem(TOKEN_KEY);
    setDraft("");
    setChatError("");
    setMessages((current) => [
      ...current,
      { role: "user", content: message },
      { role: "assistant", content: "", answer_mode: allowModelKnowledge ? "combined" : "documents" },
    ]);
    setIsSending(true);
    let requestHint = "";

    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/ai/chat`, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${token}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          organization_id: activeOrganizationId,
          conversation_id: conversationId,
          subject: activeSubject || null,
          allow_model_knowledge: allowModelKnowledge,
          message,
        }),
      });
      const requestId = response.headers.get("X-Request-ID");
      if (requestId) requestHint = " ID: " + requestId;
      if (!response.ok) {
        const result = await response.json().catch(() => ({}));
        if (response.status === 503) {
          setMessages((current) => current.slice(0, -2));
          setDraft((current) => current || message);
        }
        throw new Error(result.detail || "Не удалось получить ответ модели.");
      }
      if (!response.body) throw new Error("Браузер не поддерживает потоковый ответ.");

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let answer = "";

      function handleEvent(event) {
        const dataLine = event.split(/\r?\n/).find((line) => line.startsWith("data:"));
        if (!dataLine) return;
        const data = JSON.parse(dataLine.slice(5).trim());
        if (data.error) throw new Error(data.error);
        if (data.warning) setChatError(data.warning + requestHint);
        if (data.token) {
          answer += data.token;
          setMessages((current) => {
            const next = [...current];
            const lastIndex = next.length - 1;
            if (next[lastIndex]?.role === "assistant") {
              next[lastIndex] = { ...next[lastIndex], content: answer };
            }
            return next;
          });
        }
        if (data.sources) {
          setMessages((current) => {
            const next = [...current];
            const lastIndex = next.length - 1;
            if (next[lastIndex]?.role === "assistant") {
              next[lastIndex] = { ...next[lastIndex], sources: data.sources, answer_mode: data.answer_mode };
            }
            return next;
          });
        }
        if (data.conversation_id) setConversationId(data.conversation_id);
      }

      while (true) {
        const { done, value } = await reader.read();
        buffer += decoder.decode(value, { stream: !done });
        const events = buffer.split(/\r?\n\r?\n/);
        buffer = events.pop() || "";
        events.forEach(handleEvent);
        if (done) break;
      }
      if (buffer.trim()) handleEvent(buffer);
    } catch (requestError) {
      setChatError((requestError.message || "Не удалось связаться с backend.") + requestHint);
    } finally {
      setIsSending(false);
    }
  }

  async function uploadDocuments(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const selectedFiles = [
      ...Array.from(form.elements.files.files),
      ...Array.from(form.elements.folder.files),
    ];
    const files = selectedFiles.filter(isLecture);
    if (!activeOrganizationId) return;
    if (!files.length) {
      setDocumentError("Выберите файлы .doc, .docx или .pdf.");
      return;
    }
    const replaceId = form.elements.replace_id?.value || "";
    if (replaceId && files.length !== 1) {
      setDocumentError("Для переиндексации выберите ровно один файл.");
      return;
    }
    if (files.some((file) => !lectureSubject(file, uploadSubject))) {
      setDocumentError("Укажите предмет для отдельных файлов. Выбранные файлы сохранены.");
      setUploadStatus("");
      form.querySelector("#lecture-subject").focus();
      return;
    }
    setIsUploading(true);
    setDocumentError("");
    setUploadStatus("");
    let uploaded = 0;
    const failures = [];
    try {
      for (const [index, file] of files.entries()) {
        setUploadStatus(`Загружаем ${index + 1} из ${files.length}: ${file.name}`);
        const subject = lectureSubject(file, uploadSubject);
        const formData = new FormData();
        formData.append("file", file);
        formData.append("subject", subject);
        if (replaceId) formData.append("replace_id", replaceId);
        try {
          const response = await uploadWithRetry(
            () => fetch(`${API_BASE_URL}/api/v1/knowledge/${activeOrganizationId}/documents`, {
              method: "POST",
              headers: { Authorization: `Bearer ${sessionStorage.getItem(TOKEN_KEY)}` },
              body: formData,
            }),
            (seconds) => setUploadStatus(`${file.name} · обработка занята, повтор через ${seconds} с.`),
          );
          if (response.ok) {
            uploaded += 1;
          } else {
            const result = await response.json();
            failures.push(`${file.name}: ${result.detail || "ошибка загрузки"}`);
          }
        } catch (requestError) {
          failures.push(`${file.name}: ${requestError.message || "ошибка сети"}`);
        }
      }
      if (uploaded) form.reset();
      const response = await fetch(
        `${API_BASE_URL}/api/v1/knowledge/${activeOrganizationId}/documents`,
        { headers: { Authorization: `Bearer ${sessionStorage.getItem(TOKEN_KEY)}` } },
      );
      if (!response.ok) throw new Error("Не удалось обновить список материалов.");
      setDocuments(await response.json());
      setUploadStatus(`Загружено ${uploaded} из ${files.length} документов.`);
      if (failures.length) setDocumentError(failures.join("\n"));
    } catch (requestError) {
      setDocumentError(requestError.message || "Не удалось загрузить материал.");
      setUploadStatus(uploaded ? `Успешно загружено до ошибки: ${uploaded}.` : "");
    } finally {
      setIsUploading(false);
    }
  }

  async function deleteKnowledgeDocument(id) {
    if (!window.confirm("Удалить материал и его фрагменты из поиска?")) return;
    setDeleting(true);
    setDocumentError("");
    try {
      const response = await fetch(
        `${API_BASE_URL}/api/v1/knowledge/${activeOrganizationId}/documents/${id}`,
        { method: "DELETE", headers: { Authorization: `Bearer ${sessionStorage.getItem(TOKEN_KEY)}` } },
      );
      if (!response.ok) throw new Error("Не удалось удалить материал. Попробуйте снова.");
      setDocuments((current) => current.filter((item) => item.id !== id));
    } catch (error) { setDocumentError(error.message); }
    finally { setDeleting(false); }
  }

  async function formatDiploma(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const file = form.elements.file.files[0];
    const inspect = event.nativeEvent.submitter?.value === "inspect";
    setWordReview(null);
    setFormatError("");
    setFormatStatus("");
    if (!file) {
      setFormatError("Выберите документ .docx.");
      return;
    }

    setIsFormatting(true);
    try {
      const formData = new FormData();
      formData.append("file", file);
      const response = await fetch(`${API_BASE_URL}/api/v1/documents/${inspect ? "inspect" : "format"}`, {
        method: "POST",
        headers: { Authorization: `Bearer ${sessionStorage.getItem(TOKEN_KEY)}` },
        body: formData,
      });
      if (!response.ok) {
        const result = await response.json();
        throw new Error(result.detail || "Не удалось оформить документ.");
      }

      if (inspect) {
        setWordReview(await response.json());
        return;
      }
      const documentBlob = await response.blob();
      const downloadUrl = URL.createObjectURL(documentBlob);
      const link = document.createElement("a");
      link.href = downloadUrl;
      link.download = `${file.name.replace(/\.docx$/i, "")}_formatted.docx`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(downloadUrl), 1000);
      const report = response.headers.get("X-Formatting-Report") || "";
      const paragraphs = report.match(/paragraphs=(\d+)/)?.[1] || "0";
      const headings = report.match(/headings=(\d+)/)?.[1] || "0";
      const status = paragraphs === "0" ? "Файл оставлен без изменений." : `Исправлено абзацев: ${paragraphs}.`;
      setFormatStatus(`${status} Распознано заголовков: ${headings}.${structureWarnings(response)}`);
      form.reset();
    } catch (requestError) {
      setFormatError(requestError.message || "Не удалось связаться с backend.");
    } finally {
      setIsFormatting(false);
    }
  }

  async function formatRawText(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const rawText = form.elements.text.value.trim();
    const file = form.elements.raw_file.files[0];
    setRawTextError("");
    setRawTextStatus("");

    if (file && rawText) {
      setRawTextError("Вставьте текст или выберите файл .txt или .pdf.");
      return;
    }
    if (!file && !rawText) {
      setRawTextError("Вставьте текст работы или выберите файл .txt или .pdf.");
      return;
    }

    setIsFormattingText(true);
    try {
      const formData = new FormData();
      formData.append("title", form.elements.title.value);
      formData.append("student_name", form.elements.student_name.value);
      formData.append("group_name", form.elements.group_name.value);
      formData.append("supervisor_name", form.elements.supervisor_name.value);
      if (file) formData.append("file", file);
      else formData.append("text", rawText);

      const response = await fetch(`${API_BASE_URL}/api/v1/documents/format-text`, {
        method: "POST",
        headers: { Authorization: `Bearer ${sessionStorage.getItem(TOKEN_KEY)}` },
        body: formData,
      });
      if (!response.ok) {
        const result = await response.json();
        throw new Error(result.detail || "Не удалось оформить текст.");
      }

      const downloadUrl = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = downloadUrl;
      link.download = "diploma_formatted.docx";
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(downloadUrl), 1000);
      setRawTextStatus("Документ создан: титульная страница, оглавление, номера страниц и стили заголовков. Откройте Word и обновите поля: Ctrl+A, F9. Проверьте титульную страницу, таблицы и формулы." + structureWarnings(response));
      form.reset();
    } catch (requestError) {
      setRawTextError(requestError.message || "Не удалось связаться с backend.");
    } finally {
      setIsFormattingText(false);
    }
  }

  const adminMembership = profile?.memberships.find(
    (item) => item.organization_id === activeOrganizationId && item.role === "admin",
  );
  const availableSubjects = [...new Set(documents.map((document) => document.subject))].sort();

  return (
    <main className={`page-shell ${profile ? "workspace-shell" : "login-shell"}`}>
      <header className="topbar">
        <a className="brand" href="/">
          <span className="brand-mark">D</span>
          <span>Department AI Platform</span>
        </a>
        {profile && <button className="mobile-logout" type="button" onClick={handleLogout}>Выйти</button>}
        <span className="local-label">Локальная платформа кафедры</span>
      </header>

      {profile ? (
        <div className="workspace-layout">
        <WorkspaceNavigation active={activeSection} onChange={setActiveSection}
          profile={profile} onLogout={handleLogout} />
        <section className="account-card" aria-labelledby="workspace-title">
          <header className="workspace-heading">
            <div><p className="eyebrow">Платформа кафедры</p>
              <h1 id="workspace-title">{SECTIONS.find((item) => item.id === activeSection)?.label}</h1>
              <p>{SECTIONS.find((item) => item.id === activeSection)?.description}</p>
            </div>
            {profile.memberships.length > 1 ? (
              <label className="workspace-org">
                Организация
                <select id="workspace-organization" value={activeOrganizationId}
                  disabled={isSending || isLoadingHistory || isUploading || deleting}
                  onChange={(event) => switchOrganization(event.target.value)}>
                  {profile.memberships.map((item) => (
                    <option key={item.organization_id} value={item.organization_id}>
                      {item.organization_name}
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <span className="workspace-badge">{profile.offline_mode ? "Автономный режим" : "Ваше пространство"}</span>
            )}
          </header>
          <div hidden={activeSection !== "organization"}>
          <p className="eyebrow">Личный кабинет</p>
          <h1 id="account-title">Здравствуйте, {profile.full_name}</h1>
          <p className="intro">{profile.email}</p>
          <h2>Организации</h2>
          {profile.memberships.length ? (
            <ul className="membership-list">
              {profile.memberships.map((membership) => (
                <li key={membership.organization_id}>
                  <span>{membership.organization_name}</span>
                  <span className="role-label">{membership.role}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="empty-state">Пока нет членства в организациях.</p>
          )}
          </div>
          {activeSection === "organization" && adminMembership && (
            <ChatStats key={activeOrganizationId} organization={activeOrganizationId}
              api={API_BASE_URL} tokenKey={TOKEN_KEY} />
          )}
          {activeSection === "organization" && !profile.offline_mode && adminMembership && (
            <Diagnostics membership={adminMembership} api={API_BASE_URL} tokenKey={TOKEN_KEY} />
          )}
          {activeSection === "workshop" && activeOrganizationId && (
            <Workshop key={[activeOrganizationId, ...documents.map((doc) => doc.id)].join(":")}
              api={API_BASE_URL} tokenKey={TOKEN_KEY} documents={documents} organizationId={activeOrganizationId} />
          )}
          <section hidden={activeSection !== "documents"} className="knowledge-panel" aria-label="Оформление дипломной работы">
            <div className="chat-heading">
              <div>
                <p className="eyebrow">Документы</p>
                <h2>Оформление дипломной работы</h2>
              </div>
            </div>
            <p className="empty-state">
              В основном тексте после введения или заголовка главы исправляем шрифт на Times New Roman, 14 пт.
              При повреждении титула платформы исправляем шрифт титула и заголовков. Другие титулы, таблицы, формулы и абзацы основного текста со смешанными шрифтами пропускаем.
              Поля, отступы, интервалы и явные разрывы сохраняются. Изменение шрифта может
              повлиять на автоматический перенос строк и страниц; проверьте результат в Word.
            </p>
            <form className="upload-form" onSubmit={formatDiploma}>
              <label htmlFor="diploma-file">Документ Word (.docx), до 25 МБ</label>
              <input id="diploma-file" name="file" type="file" accept=".docx" disabled={isFormatting}
                onChange={() => { setWordReview(null); setFormatStatus(""); setFormatError(""); }} />
              <button className="secondary-button" type="submit" value="inspect" disabled={isFormatting}>
                Проверить без изменений
              </button>
              <button className="primary-button" disabled={isFormatting} type="submit">
                {isFormatting ? "Обрабатываем документ…" : "Оформить и скачать"}
              </button>
            </form>
            {wordReview && <WordReview review={wordReview} />}
            {formatError && <p className="error-message" role="alert">{formatError}</p>}
            {formatStatus && <p className="empty-state" role="status">{formatStatus}</p>}
            <h3 className="raw-text-heading">Оформить готовый текст в Word</h3>
            <p className="empty-state">
              Вставьте уже написанный текст работы или загрузите TXT или PDF. Из PDF переносится только текст. Таблицы, изображения и вёрстка не сохраняются. Страницы без текста пропускаются. Титул и содержание из PDF платформы удаляются при распознавании шаблона. Для других PDF загружайте только основной текст, чтобы не продублировать титул. Заголовки введения и глав
              будут оформлены автоматически. Оглавление и номера страниц добавляются автоматически. В Word обновите поля: Ctrl+A, F9.
            </p>
            <form className="upload-form" onSubmit={formatRawText}>
              <label htmlFor="raw-title">Тема дипломной работы</label>
              <input id="raw-title" name="title" maxLength={250} required />
              <label htmlFor="raw-student">ФИО студента</label>
              <input id="raw-student" name="student_name" maxLength={150} />
              <label htmlFor="raw-group">Группа</label>
              <input id="raw-group" name="group_name" maxLength={80} />
              <label htmlFor="raw-supervisor">Руководитель</label>
              <input id="raw-supervisor" name="supervisor_name" maxLength={200} />
              <label htmlFor="raw-file">Или выберите TXT до 5 МБ или текстовый PDF до 25 МБ</label>
              <input id="raw-file" name="raw_file" type="file" accept=".txt,.pdf,text/plain,application/pdf" />
              <label htmlFor="raw-text">Текст работы, до 5 МБ</label>
              <textarea
                id="raw-text"
                name="text"
                rows={10}
                placeholder="Введение&#10;Текст введения…&#10;&#10;Глава 1. НАЗВАНИЕ ГЛАВЫ&#10;Текст главы…"
              />
              <button className="primary-button" disabled={isFormattingText} type="submit">
                {isFormattingText ? "Создаём документ…" : "Создать Word-документ"}
              </button>
            </form>
            {rawTextError && <p className="error-message" role="alert">{rawTextError}</p>}
            {rawTextStatus && <p className="empty-state" role="status">{rawTextStatus}</p>}
          </section>
          {activeSection === "organization" && adminMembership && (
            <Members key={`members-${activeOrganizationId}`} membership={adminMembership}
              api={API_BASE_URL} tokenKey={TOKEN_KEY} />
          )}
          {profile.memberships.length > 0 && (
            <section key={`knowledge-${activeOrganizationId}`} hidden={activeSection !== "knowledge"} className="knowledge-panel" aria-label="Материалы базы знаний">
              <div className="chat-heading">
                <div>
                  <p className="eyebrow">База знаний</p>
                  <h2>Лекционные материалы</h2>
                </div>
              </div>
              {profile.memberships.some((membership) =>
                membership.organization_id === activeOrganizationId && ["admin", "teacher"].includes(membership.role),
              ) && (
                <form className="upload-form" onSubmit={uploadDocuments}>
                  <label htmlFor="lecture-subject">Предмет для отдельных файлов (обязательно)</label>
                  <input
                    id="lecture-subject"
                    maxLength={120}
                    onChange={(event) => setUploadSubject(event.target.value)}
                    placeholder="Например: АГ"
                    value={uploadSubject}
                  />
                  <label htmlFor="replace-document">Загрузить новый или заменить существующий материал</label>
                  <select id="replace-document" name="replace_id">
                    <option value="">Новый материал</option>
                    {documents.map((item) => <option key={item.id} value={item.id}>
                      {item.subject} — {item.filename}
                    </option>)}
                  </select>
                  <label htmlFor="lecture-files">Выберите отдельные файлы Word или PDF с текстом</label>
                  <input id="lecture-files" name="files" type="file" accept=".doc,.docx,.pdf,application/pdf,application/msword,application/vnd.openxmlformats-officedocument.wordprocessingml.document" multiple />
                  <label htmlFor="lecture-folder">Папка предмета или общая папка с подпапками по предметам. Папки diploms пропускаются.</label>
                  <input id="lecture-folder" name="folder" type="file" accept=".doc,.docx,.pdf,application/pdf,application/msword,application/vnd.openxmlformats-officedocument.wordprocessingml.document" webkitdirectory="" directory="" multiple />
                  <button className="primary-button" disabled={isUploading || deleting} type="submit">
                    {isUploading ? "Индексируем материалы…" : "Загрузить в базу знаний"}
                  </button>
                </form>
              )}
              {documentError && <p className="error-message" role="alert">{documentError}</p>}
              {uploadStatus && <p className="empty-state" role="status">{uploadStatus}</p>}
              <ul className="document-list">
                {documents.map((document) => (
                  <li key={document.id}>
                    <span>{document.filename}</span>
                    <span className="role-label">{document.subject} · {document.chunk_count} фрагм.</span>
                    {profile.memberships.some((membership) =>
                      membership.organization_id === activeOrganizationId && ["admin", "teacher"].includes(membership.role),
                    ) && <button type="button" className="secondary-button"
                      disabled={isUploading || deleting} onClick={() => deleteKnowledgeDocument(document.id)}>Удалить</button>}
                  </li>
                ))}
                {documents.length === 0 && <li className="empty-state">Материалы пока не загружены.</li>}
              </ul>
            </section>
          )}
          {profile.memberships.length > 0 && (
            <section hidden={activeSection !== "chat"} className="chat-panel" aria-label="Чат с AI-помощником">
              <div className="chat-tools">
              <label className="organization-select-label" htmlFor="saved-conversations">
                Сохранённые диалоги
                <select id="saved-conversations" value={conversationId || ""}
                  disabled={isSending || isLoadingHistory}
                  onChange={(event) => event.target.value ? openConversation(event.target.value) : startNewConversation()}>
                  <option value="">Новый диалог</option>
                  {conversations.map((conversation) => (
                    <option key={conversation.id} value={conversation.id}>
                      {conversation.title} — {new Date(conversation.created_at).toLocaleString("ru-RU")}
                    </option>
                  ))}
                </select>
              </label>
              {isLoadingHistory && <p role="status">Обрабатываем диалог…</p>}
              {availableSubjects.length > 0 && (
                <label className="organization-select-label" htmlFor="chat-subject">
                  Предмет
                  <select
                    id="chat-subject"
                    disabled={isSending || isLoadingHistory}
                    onChange={(event) => {
                      setActiveSubject(event.target.value);
                      startNewConversation();
                    }}
                    value={activeSubject}
                  >
                    <option value="">Все предметы</option>
                    {activeSubject && !availableSubjects.includes(activeSubject) && (
                      <option value={activeSubject}>{activeSubject} (материалы недоступны)</option>
                    )}
                    {availableSubjects.map((subject) => (
                      <option key={subject} value={subject}>{subject}</option>
                    ))}
                  </select>
                </label>
              )}
                <div className="dialog-actions">
                  <button className="secondary-button new-chat-button" type="button"
                    onClick={startNewConversation} disabled={isSending || isLoadingHistory}>+ Новый чат</button>
                  {conversationId && <>
                    <button type="button" disabled={isSending || isLoadingHistory}
                      onClick={renameConversation}>Переименовать</button>
                    <button type="button" disabled={isSending || isLoadingHistory}
                      onClick={deleteConversation}>Удалить</button>
                  </>}
                </div>
              </div>
              {profile.offline_mode ? (
                <p className="answer-mode">Локальный поиск по словам · Только цитаты</p>
              ) : <div className="answer-mode">
                <label htmlFor="model-knowledge">
                  <input id="model-knowledge" type="checkbox" checked={allowModelKnowledge}
                    disabled={isSending || isLoadingHistory}
                    onChange={(event) => setAllowModelKnowledge(event.target.checked)} />
                  Дополнять ответ знаниями модели
                </label>
                <p>{allowModelKnowledge
                  ? "Документы + Qwen: дополнения модели будут отмечены отдельно."
                  : "Только документы: найденные отрывки без генерации Qwen."}</p>
              </div>}
              <div className="chat-messages" ref={messagesElement} aria-live="polite"
                onScroll={(event) => {
                  const element = event.currentTarget;
                  const nearBottom = element.scrollHeight - element.scrollTop - element.clientHeight < 80;
                  followLatest.current = nearBottom;
                  setShowLatestButton(!nearBottom);
                }}>
                {messages.length === 0 && (
                  <p className="chat-empty">Напиши вопрос, чтобы начать разговор с помощником.</p>
                )}
                {messages.map((item, index) => (
                  <article className={`chat-message ${item.role}`} key={`${index}-${item.role}`}>
                    <span>{item.role === "user" ? "Вы" : "Помощник"}</span>
                    {item.role === "assistant" && <small className="answer-mode-badge">
                      {item.answer_mode === "documents" ? "Только документы"
                        : item.answer_mode === "combined" ? "С дополнениями модели" : "Режим не сохранён"}
                    </small>}
                    <MessageBody item={item} question={messages[index - 1]?.content || ""} />
                    {item.role === "assistant" && item.content && !isSending && (
                      <button className="copy-answer-button" type="button"
                        onClick={() => copyAnswer(item)}>{item.answer_mode === "documents" && item.sources?.length ? "Копировать полные фрагменты" : "Копировать ответ"}</button>
                    )}
                  </article>
                ))}
                {isSending && <p className="chat-empty">{allowModelKnowledge ? "Qwen готовит ответ…" : "Ищем цитаты…"}</p>}
              </div>
              {showLatestButton && <button className="secondary-button latest-message-button"
                type="button" onClick={scrollToLatest}>К последнему сообщению ↓</button>}
              {copyStatus && <p className="empty-state" role="status">{copyStatus}</p>}
              {chatError && <p className="error-message" role="alert">{chatError}</p>}
              <form className="chat-form" onSubmit={sendMessage}>
                <textarea
                  aria-label="Сообщение помощнику"
                  onChange={(event) => setDraft(event.target.value)}
                  placeholder="Напиши сообщение…"
                  rows={1}
                  value={draft}
                />
                <button className="primary-button" aria-label="Отправить" disabled={isSending || !draft.trim()} type="submit">
                  <span>{isSending ? "Отправка…" : "Отправить"}</span>
                  <span aria-hidden="true">↑</span>
                </button>
              </form>
            </section>
          )}
          {!profile.memberships.length && ["chat", "knowledge", "workshop"].includes(activeSection) && (
            <p className="chat-empty">Для работы с этим разделом нужно членство в организации.</p>
          )}
        </section>
        </div>
      ) : (
        <section className="login-card" aria-labelledby="login-title">
          <p className="eyebrow">Вход в платформу</p>
          <h1 id="login-title">{joining ? "Принять приглашение" : "Войдите в аккаунт кафедры"}</h1>
          <p className="login-description">{joining ? "Для нового аккаунта укажите имя и придумайте пароль от 12 символов. Если аккаунт уже есть, используйте свой пароль." : "Введите email и пароль своего аккаунта."}</p>
          <form className="login-form" onSubmit={handleSubmit}>
            <label htmlFor="email">Email</label>
            <input
              disabled={isLoading}
              autoComplete="username"
              id="email"
              onChange={(event) => setEmail(event.target.value)}
              required
              type="email"
              value={email}
            />
            {joining && <>
              <label htmlFor="invite-code">Код от администратора</label>
              <input id="invite-code" name="code" autoComplete="off" required maxLength={128} />
              <label htmlFor="full-name">Имя и фамилия для нового аккаунта</label>
              <input id="full-name" name="full_name" autoComplete="name" maxLength={200} />
            </>}
            <label htmlFor="password">Пароль</label>
            <input
              disabled={isLoading}
              autoComplete={joining ? "off" : "current-password"}
              id="password"
              onChange={(event) => setPassword(event.target.value)}
              required
              type="password"
              value={password}
            />
            {error && <p className="error-message" role="alert">{error}</p>}
            <button className="primary-button" disabled={isLoading} type="submit">
              {isLoading ? "Входим…" : joining ? "Присоединиться" : "Войти"}
            </button>
            <button className="secondary-button" type="button" disabled={isLoading}
              onClick={() => { setJoining(!joining); setPassword(""); setError(""); }}>
              {joining ? "Вернуться ко входу" : "У меня есть приглашение"}
            </button>
          </form>
        </section>
      )}

      <footer className="footer">Department AI Platform · Пространство для учёбы и исследований</footer>
    </main>
  );
}
