from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import os
import struct
import sys
from threading import Event

import pytest

from serpens.runtime import CommandContext
from serpens import worker
from serpens.worker import WorkerEntry, WorkerExited, WorkerFailed, WorkerPool, read_frame, write_frame


def test_frames_round_trip_unicode_and_reject_a_partial_frame():
    output = BytesIO()
    write_frame(output, {"note": "笔记\ud800"})
    output.seek(0)
    assert read_frame(output) == {"note": "笔记\ud800"}
    with pytest.raises(EOFError):
        read_frame(BytesIO(struct.pack("!I", 20) + b"{}"))


@pytest.fixture
def entry(tmp_path):
    source = tmp_path / "stage5_handler.py"
    source.write_text('''
import os
import sys
import time

def run(*, collection, action):
    print("plugin stdout stays outside the command protocol")
    if action == "crash":
        os._exit(31)
    if action == "slow":
        time.sleep(30)
    if action == "big":
        return "x" * 300000
    return {"collection": collection, "pid": os.getpid(), "prefix": sys.prefix}
''', encoding="utf-8")
    return WorkerEntry("stage5_handler", "run", tmp_path, source)


def test_worker_crash_does_not_retry_and_later_request_runs(entry):
    with WorkerPool() as workers:
        audits = []
        scope = ("collection", "personal")
        args = {"collection": "personal", "action": "crash"}
        with pytest.raises(WorkerExited):
            workers.run(("doc", "1"), entry, args, scope, CommandContext(), lambda *row: audits.append(row))
        assert [row[0] for row in audits] == ["worker_spawn", "worker_exit"]
        result = workers.run(("doc", "2"), entry, dict(args, action="read"), scope,
                             CommandContext(), lambda *row: audits.append(row))
        assert result["collection"] == "personal"
        assert result["pid"] != os.getpid()
        assert result["pid"] == audits[-2][2]
        assert result["prefix"] == sys.prefix
        assert workers.active_pids() == ()


def test_shutdown_terminates_running_child_and_reaps_pipes(entry):
    workers = WorkerPool()
    spawned = Event()
    audits = []

    def record(*row):
        audits.append(row)
        if row[0] == "worker_spawn":
            spawned.set()

    with ThreadPoolExecutor() as executor:
        future = executor.submit(
            workers.run, ("doc", "1"), entry, {"collection": "personal", "action": "slow"},
            ("collection", "personal"), CommandContext(), record,
        )
        try:
            assert spawned.wait(5)
            assert len(workers.active_pids()) == 1
        finally:
            workers.close()
        with pytest.raises(WorkerExited):
            future.result(timeout=5)
    assert [row[0] for row in audits] == ["worker_spawn", "worker_exit"]
    assert workers.active_pids() == ()


def test_large_worker_result_uses_the_protocol_size_error(entry):
    with WorkerPool() as workers:
        with pytest.raises(WorkerFailed, match="RESPONSE_TOO_LARGE"):
            workers.run(("doc", "size"), entry, {"collection": "personal", "action": "big"},
                        ("collection", "personal"), CommandContext())
        assert workers.active_pids() == ()


def test_worker_that_disconnects_after_handshake_is_reaped(entry, monkeypatch):
    real_popen = worker.subprocess.Popen
    script = """
import os, sys
from serpens.worker import write_frame
os.close(0)
write_frame(sys.stdout.buffer, {"type": "ready", "v": 1, "pid": os.getpid(), "prefix": sys.prefix})
os._exit(31)
"""

    def popen(command, **options):
        return real_popen([*command[:3], script, *command[4:]], **options)

    monkeypatch.setattr(worker.subprocess, "Popen", popen)
    with WorkerPool() as workers:
        audits = []
        with pytest.raises(WorkerExited):
            workers.run(("doc", "1"), entry, {"collection": "personal", "action": "read"},
                        ("collection", "personal"), CommandContext(), lambda *row: audits.append(row))
        assert workers.active_pids() == ()
        assert [event[0] for event in audits] == ["worker_spawn", "worker_exit"]
