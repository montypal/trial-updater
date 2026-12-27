"""Background work: one thread handles incoming messages in order, another
wakes up every 30 seconds to send check-ins that are due."""
import logging
import queue
import threading
import time

from . import config, engine

log = logging.getLogger("trialupdater.worker")

_jobs = queue.Queue()
_started = False
_start_lock = threading.Lock()


def submit(function, *args, **kwargs):
    _jobs.put((function, args, kwargs))


def busy():
    return _jobs.unfinished_tasks > 0


def wait_until_idle():
    _jobs.join()


def _run_jobs():
    while True:
        function, args, kwargs = _jobs.get()
        try:
            function(*args, **kwargs)
        except Exception:                       # keep the worker alive whatever happens
            log.exception("A background job failed")
        finally:
            _jobs.task_done()


def _run_scheduler():
    while True:
        try:
            engine.expire_stale()
            engine.run_due_outreach()
        except Exception:
            log.exception("The scheduler tick failed")
        time.sleep(30)


def start():
    global _started
    with _start_lock:
        if _started:
            return
        _started = True
        threading.Thread(target=_run_jobs, name="inbound-worker", daemon=True).start()
        if config.SCHEDULER_ENABLED:
            threading.Thread(target=_run_scheduler, name="scheduler", daemon=True).start()
