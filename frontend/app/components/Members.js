import { useEffect, useState } from "react";

const roles = { admin: "Администратор", teacher: "Преподаватель", student: "Студент" };

async function request(url, tokenKey, method = "GET", data) {
  const response = await fetch(url, {
    method,
    headers: {
      Authorization: `Bearer ${sessionStorage.getItem(tokenKey)}`,
      "Content-Type": "application/json",
    },
    body: data ? JSON.stringify(data) : undefined,
  });
  if (response.status === 204) return;
  const result = await response.json();
  if (!response.ok) {
    if (response.status === 403) throw new Error("Недостаточно прав.");
    if (response.status === 401) throw new Error("Войдите в аккаунт заново.");
    throw new Error(typeof result.detail === "string" ? result.detail : "Проверьте введённые данные.");
  }
  return result;
}

export default function Members({ membership, api, tokenKey }) {
  const base = `${api}/api/v1/organizations/${membership.organization_id}`;
  const [members, setMembers] = useState([]);
  const [pending, setPending] = useState([]);
  const [issued, setIssued] = useState(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let active = true;
    setBusy(true);
    setError("");
    Promise.all([request(`${base}/members`, tokenKey), request(`${base}/invitations`, tokenKey)])
      .then(([users, invites]) => {
        if (!active) return;
        setMembers(users);
        setPending(invites);
      })
      .catch(() => {
        if (active) setError("Не удалось загрузить списки. Обновите данные.");
      })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [base, tokenKey, version]);

  async function change(path, method, data) {
    setBusy(true);
    setError("");
    try {
      const result = await request(`${base}/${path}`, tokenKey, method, data);
      if (result?.code) setIssued(result);
      if (path === "invitations/cancel" && data.email === issued?.email) setIssued(null);
      setVersion((value) => value + 1);
    } catch (failure) {
      setError(failure.message || "Не удалось сохранить изменения.");
      setBusy(false);
    }
  }

  function invite(event) {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(event.currentTarget));
    if (pending.some((item) => item.email === data.email.trim().toLowerCase()) &&
        !window.confirm("Заменить действующий код? Старый перестанет работать.")) return;
    change("invitations", "POST", data);
  }

  return (
    <section className="members-section organization-members">
      <h2>Участники · {membership.organization_name}</h2>
      <form className="invite-form" onSubmit={invite}>
        <label>Email<input name="email" type="email" autoComplete="off" maxLength={320} required /></label>
        <label>Роль<select name="role">
          <option value="student">Студент</option>
          <option value="teacher">Преподаватель</option>
        </select></label>
        <button type="submit" disabled={busy} className="primary-button">Создать приглашение</button>
      </form>
      {issued && (
        <div className="invite-code" role="status">
          <strong>{issued.email} · {roles[issued.role]}</strong>
          <p>Передайте код лично. Он действует 24 часа и виден только сейчас.</p>
          <input aria-label="Одноразовый код" readOnly onFocus={(e) => e.target.select()} value={issued.code} />
          <button type="button" className="secondary-button" onClick={() => setIssued(null)}>Скрыть</button>
        </div>
      )}
      {error && <p className="error-message" role="alert">{error}</p>}
      {pending.length > 0 && <>
        <h3>Ждут подтверждения</h3>
        <ul className="member-list">
          {pending.map((item) => (
            <li key={item.email}>
              <div><strong>{item.email}</strong><span>{roles[item.role]} · до {new Date(item.expires_at).toLocaleString("ru-RU")}</span></div>
              <button type="button" className="secondary-button" disabled={busy}
                onClick={() => change("invitations/cancel", "POST", { email: item.email })}>Отменить</button>
            </li>
          ))}
        </ul>
      </>}
      <h3>В организации · {members.length}</h3>
      <ul className="member-list">
        {members.map((user) => (
          <li key={user.user_id}>
            <div><strong>{user.full_name}</strong><span>{user.email}</span></div>
            {user.role === "admin" ? <span className="role-label">{roles.admin}</span> : (
              <div className="member-actions">
                <select disabled={busy} aria-label={`Роль ${user.email}`} value={user.role}
                  onChange={(event) => {
                    const role = event.target.value;
                    if (window.confirm(`Назначить роль «${roles[role]}» для ${user.email}?`))
                      change(`members/${user.user_id}`, "PATCH", { role });
                  }}>
                  <option value="student">Студент</option>
                  <option value="teacher">Преподаватель</option>
                </select>
                <button type="button" disabled={busy} className="secondary-button"
                  onClick={() => {
                    if (window.confirm(`Закрыть ${user.email} доступ к организации «${membership.organization_name}»? Аккаунт сохранится.`))
                      change(`members/${user.user_id}`, "DELETE");
                  }}>Отозвать доступ</button>
              </div>
            )}
          </li>
        ))}
      </ul>
      <button type="button" className="secondary-button refresh-members" disabled={busy}
        onClick={() => { setIssued(null); setVersion((value) => value + 1); }}>
        {busy ? "Обновляем…" : "Обновить данные"}
      </button>
    </section>
  );
}
