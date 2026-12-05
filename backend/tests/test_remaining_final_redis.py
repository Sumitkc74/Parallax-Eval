"""Redis queue backend (optional transport) + CI action majors.

No real Redis and no redis package needed: the client is injected.
The DB lease (runner claim) is unchanged; Redis only carries ids.
"""
import asyncio
import sys
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks, HTTPException

from app.api.v1 import experiments as experiments_api
from app.core.config import Settings, settings
from app.services import worker_supervisor as ws
from app.services.worker_supervisor import (
    QueueUnavailableError,
    RedisQueueBackend,
    WorkerSupervisor,
    get_queue_backend,
    supervisor,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


class FakeRedis:
    """Minimal async list client: rpush/lpop/blpop/ping."""

    def __init__(self, fail=False):
        self.items = deque()
        self.fail = fail
        self.pings = 0
        self.closed = False

    def _check(self):
        if self.fail:
            raise ConnectionError("redis unreachable")

    async def ping(self):
        self._check()
        self.pings += 1
        return True

    async def rpush(self, key, value):
        self._check()
        self.items.append(value)
        return len(self.items)

    async def lpop(self, key):
        self._check()
        return self.items.popleft() if self.items else None

    async def blpop(self, key, timeout=0):
        self._check()
        if self.items:
            return (key, self.items.popleft())
        await asyncio.sleep(3600)

    async def aclose(self):
        self.closed = True


# --- config ---------------------------------------------------------------

def test_queue_config_defaults_to_db_and_redis_needs_url():
    assert Settings().QUEUE_BACKEND == "db"
    with pytest.raises(Exception, match="REDIS_URL"):
        Settings(QUEUE_BACKEND="redis")
    ok = Settings(QUEUE_BACKEND="redis", REDIS_URL="redis://localhost:6379/0")
    assert ok.QUEUE_BACKEND == "redis"
    with pytest.raises(Exception, match="REDIS_URL"):
        Settings(QUEUE_BACKEND="redis", REDIS_URL="http://localhost:6379")
    with pytest.raises(Exception, match="not implemented"):
        Settings(QUEUE_BACKEND="celery")
    with pytest.raises(Exception, match="REDIS_QUEUE_KEY"):
        Settings(REDIS_QUEUE_KEY="  ")
    with pytest.raises(Exception, match="REDIS_BLOCK_TIMEOUT_SECONDS"):
        Settings(REDIS_BLOCK_TIMEOUT_SECONDS=0)


def test_redis_is_optional_dependency_only():
    req = (REPO_ROOT / "backend" / "requirements.txt").read_text()
    assert not any(
        line.strip().lower().startswith("redis")
        for line in req.splitlines()
        if not line.strip().startswith("#")
    )
    optional = (REPO_ROOT / "backend" / "requirements-redis.txt").read_text()
    assert "redis>=" in optional


# --- backend behaviour with injected fake ---------------------------------

@pytest.mark.asyncio
async def test_redis_enqueue_fifo_and_run_once_pops_transient_key():
    fake = FakeRedis()
    sup = WorkerSupervisor()
    backend = RedisQueueBackend(client=fake, supervisor_instance=sup)
    assert backend.implemented and backend.name == "redis"
    await backend.ensure_available()
    assert fake.pings == 1

    sup.register_transient_key("exp-1", "secret-key")
    await backend.enqueue("exp-1")
    await backend.enqueue(b"exp-2".decode())
    # Only ids travel through Redis; the key never does.
    assert list(fake.items) == ["exp-1", "exp-2"]

    calls = []

    async def runner(exp_id, session_factory=None, custom_api_key=None, recovered=False):
        calls.append((exp_id, custom_api_key, recovered))

    started = await backend.run_once(object(), runner)
    assert started == 2
    assert calls == [("exp-1", "secret-key", True), ("exp-2", None, True)]
    assert await backend.run_once(object(), runner) == 0


@pytest.mark.asyncio
async def test_redis_run_once_decodes_bytes():
    fake = FakeRedis()
    fake.items.append(b"exp-bytes")
    backend = RedisQueueBackend(client=fake, supervisor_instance=WorkerSupervisor())
    seen = []

    async def runner(exp_id, **kwargs):
        seen.append(exp_id)

    assert await backend.run_once(object(), runner) == 1
    assert seen == ["exp-bytes"]


@pytest.mark.asyncio
async def test_redis_unavailable_fails_explicitly_without_leaking_url():
    backend = RedisQueueBackend(
        "redis://user:hunter2@localhost:6379/0",
        client=FakeRedis(fail=True),
        supervisor_instance=WorkerSupervisor(),
    )
    with pytest.raises(QueueUnavailableError, match="no DB-queue") as exc:
        await backend.enqueue("exp-1")
    assert "hunter2" not in str(exc.value)
    with pytest.raises(QueueUnavailableError):
        await backend.ensure_available()
    with pytest.raises(QueueUnavailableError):
        await backend.run_once(object(), lambda *a, **k: None)


@pytest.mark.asyncio
async def test_redis_missing_url_or_package_fails_explicitly(monkeypatch):
    backend = RedisQueueBackend(supervisor_instance=WorkerSupervisor())
    with pytest.raises(QueueUnavailableError, match="REDIS_URL"):
        await backend.enqueue("exp-1")

    # Simulate the optional package being absent.
    monkeypatch.setitem(sys.modules, "redis", None)
    monkeypatch.setitem(sys.modules, "redis.asyncio", None)
    backend = RedisQueueBackend(
        "redis://localhost:6379/0", supervisor_instance=WorkerSupervisor()
    )
    with pytest.raises(QueueUnavailableError, match="requirements-redis"):
        await backend.ensure_available()


@pytest.mark.asyncio
async def test_redis_recover_pending_reenqueues_claimable():
    fake = FakeRedis()
    sup = WorkerSupervisor()

    async def claimable(session_factory, **kwargs):
        return ["exp-a", "exp-b"]

    sup.claimable_experiment_ids = claimable
    backend = RedisQueueBackend(client=fake, supervisor_instance=sup)
    assert await backend.recover_pending(object()) == 2
    assert list(fake.items) == ["exp-a", "exp-b"]


@pytest.mark.asyncio
async def test_redis_loop_consumes_and_stops():
    fake = FakeRedis()
    backend = RedisQueueBackend(
        client=fake, supervisor_instance=WorkerSupervisor(),
        block_timeout_seconds=0.1,
    )
    await backend.enqueue("exp-loop")
    done = asyncio.Event()
    seen = []

    async def runner(exp_id, **kwargs):
        seen.append(exp_id)
        done.set()

    backend.start_loop(object(), runner)
    await asyncio.wait_for(done.wait(), timeout=5)
    await backend.stop_loop()
    assert seen == ["exp-loop"]
    # Injected clients are not owned/closed by the backend.
    assert fake.closed is False


def test_get_queue_backend_redis_cached_and_unknown_rejected(monkeypatch):
    monkeypatch.setattr(settings, "REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setattr(ws, "_configured_backend", None)
    monkeypatch.setattr(ws, "_configured_backend_key", None)
    first = get_queue_backend("redis")
    assert isinstance(first, RedisQueueBackend) and first.implemented
    assert get_queue_backend("redis") is first
    with pytest.raises(ValueError, match="not implemented"):
        get_queue_backend("celery")


# --- API launch path --------------------------------------------------------

@pytest.mark.asyncio
async def test_api_launch_redis_enqueues_id_only(monkeypatch):
    fake = FakeRedis()
    backend = RedisQueueBackend(client=fake, supervisor_instance=supervisor)
    monkeypatch.setattr(settings, "QUEUE_BACKEND", "redis")
    monkeypatch.setattr(experiments_api, "get_queue_backend", lambda: backend)
    tasks = BackgroundTasks()
    exp = SimpleNamespace(id="exp-api", status="PENDING")
    await experiments_api._launch_experiment(tasks, exp, "transient")
    assert list(fake.items) == ["exp-api"]
    assert tasks.tasks == []
    assert supervisor.pop_transient_key("exp-api") == "transient"


@pytest.mark.asyncio
async def test_api_launch_redis_unavailable_is_503_not_fallback(monkeypatch):
    backend = RedisQueueBackend(
        client=FakeRedis(fail=True), supervisor_instance=supervisor
    )
    monkeypatch.setattr(settings, "QUEUE_BACKEND", "redis")
    monkeypatch.setattr(experiments_api, "get_queue_backend", lambda: backend)
    tasks = BackgroundTasks()
    exp = SimpleNamespace(id="exp-down", status="PENDING")
    with pytest.raises(HTTPException) as exc:
        await experiments_api._launch_experiment(tasks, exp, "transient")
    assert exc.value.status_code == 503
    assert "PENDING" in exc.value.detail
    assert tasks.tasks == []  # no silent BackgroundTask/DB fallback
    assert supervisor.pop_transient_key("exp-down") is None


# --- CI actions (item 6) ----------------------------------------------------

def test_ci_actions_are_node24_majors_without_force_env():
    ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert "FORCE_JAVASCRIPT_ACTIONS_TO_NODE24" not in ci
    assert "actions/checkout@v6" in ci
    assert "actions/checkout@v4" not in ci
    assert "actions/setup-python@v6" in ci
    assert "actions/setup-python@v5" not in ci
    assert "gitleaks/gitleaks-action@v3" in ci
    assert "gitleaks/gitleaks-action@v2" not in ci
    # Composite action (internally actions/cache@v5): v2 is current.
    assert "subosito/flutter-action@v2" in ci
