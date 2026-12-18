const compactLabels = { chat: "Чат", knowledge: "Лекции", workshop: "Практикум", documents: "Работы", organization: "Профиль" };
const SECTIONS = [
  { id: "chat", label: "AI-помощник", mark: "✦", description: "Вопросы и работа с лекциями" },
  { id: "knowledge", label: "База знаний", mark: "▤", description: "Материалы ваших предметов" },
  { id: "workshop", label: "Практикум", mark: "◇", description: "Самопроверка и сравнение цитат из лекций" },
  { id: "documents", label: "Документы", mark: "▧", description: "Оформление учебных работ" },
  { id: "organization", label: "Организация", mark: "◎", description: "Профиль и участники" },
];

export { SECTIONS };

export default function WorkspaceNavigation({ active, onChange, profile, onLogout }) {
  return (
    <aside className="workspace-sidebar">
      <div className="sidebar-caption">Рабочее пространство</div>
      <nav aria-label="Разделы платформы">
        {SECTIONS.map((section) => (
          <button key={section.id} type="button" className="navigation-item"
            aria-current={active === section.id ? "page" : undefined}
            onClick={() => onChange(section.id)}>
            <span className="navigation-mark" aria-hidden="true">{section.mark}</span>
            <span className="section-label">{section.label}</span>
            <span className="compact-label">{compactLabels[section.id]}</span>
          </button>
        ))}
      </nav>
      <div className="sidebar-profile">
        <span className="profile-avatar" aria-hidden="true">{profile.full_name?.slice(0, 1)}</span>
        <div><strong>{profile.full_name}</strong><small>{profile.email}</small></div>
      </div>
      <button className="sidebar-logout" type="button" onClick={onLogout}>Выйти из аккаунта</button>
    </aside>
  );
}
