import os

# Hermetic test environment: force deterministic settings BEFORE the app
# (and its Settings, which also reads .env files) is imported, and drop
# ambient proxy variables (a malformed NO_PROXY entry otherwise breaks
# httpx client construction in unrelated tests). Env vars take
# precedence over .env files in pydantic-settings.
for _proxy_var in (
    "http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
    "all_proxy", "ALL_PROXY", "no_proxy", "NO_PROXY",
):
    os.environ.pop(_proxy_var, None)
os.environ.update({
    "ENVIRONMENT": "development",
    "PUBLIC_DEMO_MODE": "false",
    "DEMO_STATIC_DIR": "",
    "USE_MOCK_LLM": "true",
    "DATABASE_URL": "sqlite+aiosqlite:///:memory:",
    "API_KEY": "",
    "OPENAI_API_KEY": "",
    "OPENAI_BASE_URL": "https://api.openai.com/v1",
    "GEMINI_API_KEY": "",
    "AZURE_OPENAI_API_KEY": "",
    "AZURE_OPENAI_ENDPOINT": "",
    "AZURE_OPENAI_DEPLOYMENT_NAME": "",
    "EMBEDDING_PROVIDER": "none",
    "EMBEDDING_MODEL": "",
    "EMBEDDING_BASE_URL": "",
    "EMBEDDING_API_KEY": "",
    "SEMANTIC_GUARDRAIL_ENABLED": "false",
    "QUEUE_BACKEND": "db",
    "REDIS_URL": "",
    "OTEL_ENABLED": "false",
    "MAX_CONCURRENT_EVALS": "3",
    "RATE_LIMIT_PER_MINUTE": "600",
    "EXPENSIVE_RATE_LIMIT_PER_MINUTE": "120",
    "CUSTOM_LLM_ALLOWED_HOSTS": "[]",
})

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import event, pool
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.seed.seed_db import seed_benchmark_dataset

# Enforce mock LLM for all automated test runs; clear any .env-derived
# optional values the forced env above cannot express.
settings.USE_MOCK_LLM = True
settings.RETAIN_RAW_GUARDRAIL_RESPONSES = None

# Isolated test DB: SQLite in-memory by default; set TEST_DATABASE_URL to a
# Postgres URL (postgresql+asyncpg://...) to run the suite against Postgres.
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "sqlite+aiosqlite:///:memory:")
_is_sqlite = TEST_DATABASE_URL.startswith("sqlite")

test_engine = create_async_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False} if _is_sqlite else {},
    # StaticPool keeps one shared connection for in-memory SQLite. Postgres
    # uses NullPool: pytest-asyncio gives each test a fresh event loop, and
    # asyncpg connections pooled across loops fail ("attached to a different
    # loop" / "another operation is in progress").
    poolclass=pool.StaticPool if _is_sqlite else pool.NullPool,
)

if _is_sqlite:
    @event.listens_for(test_engine.sync_engine, "connect")
    def _sqlite_foreign_keys(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()


TestSessionLocal = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)


from app.core import database as app_db
from app.services import experiment_runner as app_runner

app_db.async_session_maker = TestSessionLocal
app_runner.async_session_maker = TestSessionLocal


@pytest.fixture(autouse=True)
def _clean_supervisor_state():
    """No transient keys / cancellation events leak between tests."""
    from app.services.worker_supervisor import supervisor

    supervisor._transient_keys.clear()
    supervisor._cancellation_events.clear()
    yield
    supervisor._transient_keys.clear()
    supervisor._cancellation_events.clear()


@pytest_asyncio.fixture(scope="function")
async def test_db():
    """Sets up a clean test database with schema and seeds before each test."""
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with TestSessionLocal() as session:
        await seed_benchmark_dataset(session=session)
        yield session

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture(scope="function")
async def client(test_db: AsyncSession):
    """Provides an AsyncClient bound to the FastAPI app with test db override."""
    async def override_get_db():
        yield test_db

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()
