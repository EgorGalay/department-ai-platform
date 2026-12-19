from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from department_ai.api.v1.router import api_router
from department_ai.core.chat_stats import RecentChats
from department_ai.core.config.settings import Settings, get_settings
from department_ai.core.request_log import RequestLog
from department_ai.modules.knowledge.infrastructure.cleanup import cleanup_lifespan


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or get_settings()
    production = app_settings.environment.lower() == "production"
    app = FastAPI(
        title=app_settings.app_name,
        version=app_settings.app_version,
        lifespan=cleanup_lifespan if production else None,
    )

    app.state.chats = RecentChats()
    app.add_middleware(RequestLog, chats=app.state.chats)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Formatting-Report", "X-Request-ID"],
    )
    app.include_router(api_router, prefix=app_settings.api_v1_prefix)
    return app
