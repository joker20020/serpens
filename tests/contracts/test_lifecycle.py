import asyncio
import time
from threading import Event

from serpens.runtime import CommandContext, Runtime


def completions(runtime, count):
    deadline = time.monotonic() + 3
    results = []
    while len(results) < count and time.monotonic() < deadline:
        results.extend(runtime.drain())
        time.sleep(0.001)
    assert len(results) == count
    return results


def test_cancelled_running_thread_keeps_its_slot_until_it_exits():
    started = Event()
    release = Event()
    context = CommandContext()

    def slow():
        started.set()
        assert release.wait(2)
        assert context.cancelled
        return "late"

    with Runtime(workers=1, capacity=1) as runtime:
        assert runtime.submit(("doc", "first"), slow, {}, context)
        try:
            assert started.wait(2)
            runtime.cancel(("doc", "first"))
            assert not runtime.submit(("doc", "second"), lambda: "ok", {}, CommandContext())
        finally:
            release.set()
        assert completions(runtime, 1)[0].key == ("doc", "first")
        assert runtime.submit(("doc", "second"), lambda: "ok", {}, CommandContext())
        assert completions(runtime, 1)[0].value == "ok"


def test_async_cancellation_runs_cleanup_before_releasing_capacity():
    started = Event()
    cleaned = Event()

    async def slow():
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            cleaned.set()

    with Runtime(workers=1, capacity=1) as runtime:
        assert runtime.submit(("doc", "first"), slow, {}, CommandContext())
        assert started.wait(2)
        runtime.cancel(("doc", "first"))
        result = completions(runtime, 1)[0]
        assert cleaned.is_set()
        assert result.error == "CANCELLED"


def test_close_cancels_detached_background_tasks():
    cleaned = Event()
    started = Event()

    async def detached():
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            cleaned.set()

    async def launch():
        asyncio.create_task(detached())

    with Runtime() as runtime:
        assert runtime.submit(("doc", "launch"), launch, {}, CommandContext())
        assert started.wait(2)
        completions(runtime, 1)
    assert cleaned.is_set()
