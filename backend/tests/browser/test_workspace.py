"""Exercise the built Next.js client against a private offline database."""

import os
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
import uvicorn
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from department_ai.bootstrap import create_app
from department_ai.core.config.settings import Settings, get_settings
from department_ai.infrastructure.database.base import Base
from department_ai.infrastructure.database.session import get_db_session
from department_ai.modules.document_ai.infrastructure.raw_text_docx_builder import (
    RawTextDocxBuilder,
)
from department_ai.modules.identity.infrastructure.models import (
    Organization,
    OrganizationMembership,
    User,
)
from department_ai.modules.identity.infrastructure.security import hash_password

playwright = pytest.importorskip("playwright.sync_api")
FRONTEND = Path(__file__).resolve().parents[3] / "frontend"
EMAIL = "teacher@example.org"
PASSWORD = secrets.token_urlsafe(18)
TEXT = "Вектор — это направленный отрезок на плоскости."


@pytest.fixture
def workspace(tmp_path):
    with socket.socket() as spare:
        spare.bind(("127.0.0.1", 0))
        port = spare.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    settings = Settings(
        _env_file=None,
        environment="development",
        offline_mode=True,
        cors_origins=[origin],
        database_url=f"sqlite:///{(tmp_path / 'test.sqlite').as_posix()}",
        jwt_secret_key=secrets.token_hex(32),
    )
    engine = create_engine(settings.database_url)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        user = User(email=EMAIL, full_name="Анна Орлова", password_hash=hash_password(PASSWORD))
        org = Organization(name="Кафедра", slug="demo")
        other = Organization(name="Факультет", slug="second")
        session.add_all([user, org, other])
        session.flush()
        session.add(OrganizationMembership(user_id=user.id, organization_id=org.id, role="admin"))
        session.add(
            OrganizationMembership(user_id=user.id, organization_id=other.id, role="student")
        )
        session.commit()

    def session_provider():
        with Session(engine, expire_on_commit=False) as db:
            yield db

    app = create_app(settings)
    app.dependency_overrides[get_db_session] = session_provider
    app.dependency_overrides[get_settings] = lambda: settings
    with socket.socket() as api:
        api.bind(("127.0.0.1", 0))
        api_port = api.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [api]}, daemon=True)
        worker.start()
        web = subprocess.Popen(
            [
                "node",
                "node_modules/next/dist/bin/next",
                "start",
                "-H",
                "127.0.0.1",
                "-p",
                str(port),
            ],
            cwd=FRONTEND,
            env={**os.environ, "NEXT_TELEMETRY_DISABLED": "1"},
        )
        try:
            with httpx.Client(trust_env=False) as http:
                for _ in range(150):
                    if web.poll() is not None:
                        pytest.fail("Build the frontend before running browser tests")
                    try:
                        if server.started and http.get(origin).is_success:
                            break
                    except (httpx.ConnectError, httpx.ConnectTimeout):
                        pass
                    time.sleep(0.1)
                else:
                    pytest.fail("Next.js did not start")
            yield origin, api_port
        finally:
            web.terminate()
            web.wait(timeout=10)
            server.should_exit = True
            worker.join(timeout=10)
            engine.dispose()


def test_student_workflow(workspace, tmp_path):
    origin, api_port = workspace

    def local_only(route):
        url = urlsplit(route.request.url)
        if url.path.startswith("/api/v1/"):
            return route.continue_(url=url._replace(netloc=f"127.0.0.1:{api_port}").geturl())
        if route.request.url.startswith(origin + "/"):
            return route.continue_()
        return route.abort()

    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get("BROWSER_CHANNEL", "msedge"))
        page = browser.new_page(viewport={"width": 1366, "height": 850})
        page.route("**/*", local_only)
        page.set_default_timeout(8000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def button(name):
            page.get_by_role("button", name=name, exact=True).click()

        def section(name):
            page.locator("nav").get_by_role("button", name=name, exact=True).click()

        def mobile(name):
            for width in [320, 360, 768, 1366]:
                page.set_viewport_size({"width": width, "height": 800})
                if width == 360:
                    page.screenshot(path=tmp_path / f"{name}.png", full_page=True)
                content = page.evaluate("document.documentElement.scrollWidth")
                if content > width:
                    errors.append(f"{name} at {width}: {content}px")
                if name == "chat" and width == 360:
                    assert (
                        page.locator(".chat-form").evaluate(
                            "form => form.getBoundingClientRect().bottom + scrollY"
                        )
                        <= 800
                    )

        page.goto(origin)
        page.locator("#email").fill(EMAIL)
        page.locator("#password").fill(PASSWORD)
        button("Войти")
        section("База знаний")
        page.locator("#lecture-subject").fill("Аналитическая геометрия")
        doc = tmp_path / "Лекция по аналитической геометрии.docx"
        doc.write_bytes(RawTextDocxBuilder().build(text="ВВЕДЕНИЕ\n" + TEXT, title="Геометрия"))
        page.locator("#lecture-files").set_input_files(doc)
        button("Загрузить в базу знаний")
        page.get_by_text("Загружено 1 из 1 документов.").wait_for()
        mobile("knowledge")
        section("AI-помощник")
        page.locator("#chat-subject").select_option(label="Аналитическая геометрия")
        page.get_by_placeholder("Напиши сообщение…").fill("Что такое вектор?")
        button("Отправить")
        preview = page.locator(".citations blockquote").first
        playwright.expect(preview).to_contain_text(TEXT)
        playwright.expect(preview).not_to_contain_text("МИНИСТЕРСТВО")
        page.locator(".message-sources summary").first.click()
        playwright.expect(page.locator(".source-excerpt").first).to_contain_text(TEXT)
        page.locator(".message-sources summary").first.click()
        mobile("chat")
        for width in (512, 1024):
            page.set_viewport_size({"width": width, "height": 640})
            assert page.locator(".workspace-sidebar").evaluate(
                "el => getComputedStyle(el).position === 'static'"
            )
            assert page.locator(".chat-messages").evaluate(
                "el => getComputedStyle(el).maxHeight === 'none'"
            )
        page.reload()
        page.locator("#saved-conversations").select_option(index=1)
        page.locator(".message-sources summary").first.wait_for()
        section("Практикум")
        page.locator("input[name=topic]").fill("вектор")
        button("Создать карточки")
        page.get_by_text("Проверить себя").first.click()
        playwright.expect(page.locator(".workshop details p").first).to_have_text(TEXT)
        mobile("practice")
        section("База знаний")
        page.locator("#lecture-files").set_input_files(doc)
        page.locator("#lecture-subject").fill("")
        page.locator("#replace-document").select_option(index=1)
        button("Загрузить в базу знаний")
        page.get_by_text("Укажите предмет для отдельных файлов.", exact=False).wait_for()
        assert page.locator("#lecture-files").evaluate("el => el.files.length") == 1
        assert page.locator("#replace-document").input_value()
        org = page.locator("#workspace-organization")
        org.select_option(label="Факультет")
        playwright.expect(page.locator(".document-list")).not_to_contain_text(doc.name)
        assert not page.locator("#lecture-files").count()
        section("AI-помощник")
        assert not page.locator(".chat-message").count()
        section("Организация")
        assert not page.locator(".invite-form").count()
        assert not page.locator('[aria-label="Статистика чата"]').count()
        org.select_option(label="Кафедра")
        section("База знаний")
        playwright.expect(page.locator(".document-list")).to_contain_text(doc.name)
        assert page.locator("#lecture-files").evaluate("el => el.files.length") == 0
        section("Документы")
        page.locator("#diploma-file").set_input_files(doc)
        button("Проверить без изменений")
        page.locator(".word-review").wait_for()
        mobile("documents")
        section("Организация")
        button("Обновить статистику")
        panel = page.locator('[aria-label="Статистика чата"]')
        playwright.expect(panel).to_contain_text("Запросов: 1 · Успешно: 1")
        playwright.expect(panel).to_contain_text("Запросов: 0")
        student = "student@example.org"
        page.locator(".invite-form input").fill(student)
        button("Создать приглашение")
        code = page.get_by_label("Одноразовый код").input_value()
        button("Скрыть")
        mobile("members")
        button("Выйти из аккаунта")
        button("У меня есть приглашение")
        page.locator("#email").fill(student)
        page.locator("#invite-code").fill(code)
        page.locator("#full-name").fill("Студент")
        page.locator("#password").fill(secrets.token_urlsafe(16))
        button("Присоединиться")
        section("База знаний")
        playwright.expect(page.locator(".document-list")).to_contain_text(doc.name)
        assert not page.locator("#lecture-files").count()
        browser.close()
        assert not errors, errors
