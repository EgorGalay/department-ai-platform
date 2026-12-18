# Department AI Platform

Платформа кафедры для работы с лекциями и учебными документами. Поддерживает поиск
цитат по предметам, чат с Qwen, самопроверку по определениям, сравнение двух источников
и оформление работ в DOCX.

## Автономный запуск без сервера кафедры

Из корня репозитория в PowerShell откройте два терминала. В первом запустите backend:

```powershell
Set-Location backend
uv run --frozen python ../scripts/offline.py
```

При первом запуске укажите email, имя администратора, название организации, её короткое
имя латиницей и пароль от 12 символов. База создаётся в `data/offline.sqlite3` отдельно
от серверных данных. При перезапуске потребуется войти заново, учётные записи сохраняются.

Во втором терминале запустите frontend:

```powershell
Set-Location frontend
npm.cmd ci
$env:NEXT_PUBLIC_API_BASE_URL = "http://127.0.0.1:8000"
npm.cmd run dev -- --webpack --hostname 127.0.0.1
```

Откройте [локальную платформу](http://127.0.0.1:3000). Установка зависимостей
может потребовать интернет. Если они уже установлены, пропустите `npm.cmd ci`.

В автономном режиме доступны приглашения, Word, загрузка лекций, поиск по словам,
история чата и практикум. Начните с небольшого DOCX или текстового PDF. Для старых
DOC нужен antiword или Word на Windows. Поиск учитывает начала слов и выбранный предмет.
Например, для «векторный» и «вектора» введите «вектор». Qwen, семантический поиск и
синхронизация с сервером отключены. SQLite должна поддерживать FTS5.

[Проверки и приглашения](docs/development/local-verification.md) · [Резервные копии](docs/development/backup-restore.md)

## Требования для локального запуска

- Python 3.12 и [uv](https://docs.astral.sh/uv/).
- Node.js 20.9 или новее и npm для frontend.

## Backend с PostgreSQL

В PowerShell из корня репозитория подготовь конфигурацию и запусти PostgreSQL:

```powershell
if (-not (Test-Path backend/.env)) { Copy-Item backend/.env.example backend/.env }
docker compose up -d database
Set-Location backend
uv sync --dev
uv run alembic upgrade head
uv run python -m department_ai.modules.identity.bootstrap_admin
uv run uvicorn department_ai.main:app --reload
```

API: `http://localhost:8000/api/v1/health`. Проверка готовности БД: `http://localhost:8000/api/v1/ready`. Документация FastAPI: `http://localhost:8000/docs`.

Команда `bootstrap_admin` интерактивно создаёт первого администратора и не передаёт пароль через shell. Открытой регистрации нет. В разработке используется локальный ключ по умолчанию; для production задайте `ENVIRONMENT=production` и сгенерируйте `JWT_SECRET_KEY` командой `python -c "import secrets; print(secrets.token_hex(32))"`.

`development-only` в примерах конфигурации предназначен только для локального запуска. Для сервера нужно задать собственные секреты через окружение.

## Frontend

В отдельном терминале из корня репозитория:

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

Frontend: `http://localhost:3000`. После входа администратору доступна диагностика в разделе «Организация».

## Структура

- `backend/src/department_ai/` — приложение FastAPI и модули.
- `backend/migrations/` и `backend/tests/` — миграции и проверки backend.
- `frontend/` — web-клиент Next.js.
- `infrastructure/`, `docker-compose.yml` — локальная инфраструктура (будет заполняться по мере добавления сервисов).
- `docs/` — архитектура и план разработки.
