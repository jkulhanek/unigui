import logging
import threading



def make_sync_throttled_dispatcher():
    lock = threading.Lock()
    next_condition = threading.Condition(lock)
    is_running = False
    will_run_index = 0

    def call(fn, *args, **kwargs):
        nonlocal is_running, will_run_index
        # If is_running is False, we can call the function immediately
        with lock:
            call_index = will_run_index
            will_run_index += 1
            _was_running = is_running
            if not is_running:
                is_running = True

        # If is_running was True, we will notify the next call so that it skips
        if _was_running:
            # First, we notify the other calls to skip their execution
            with lock:
                next_condition.notify_all()

            # Now, we wait for our own notification
            with next_condition:
                while is_running and will_run_index == call_index:
                    # We wait until we are notified that the function has finished
                    # or that we are the next one to run
                    next_condition.wait()
            # If we are here, it means we were notified that the function has finished
            if will_run_index != call_index:
                # If will_run_index has changed, it means we are not the next one to run
                return None
        try:
            return fn(*args, **kwargs)
        finally:
            with lock:
                is_running = False
                next_condition.notify_all()
    return call


def make_async_throttled_dispatcher():
    """
    Returns a callable `call(fn, *args, **kwargs)` that schedules work on a
    background thread. Multiple quick calls are throttled: only the most
    recent request is executed. Uses a Condition (no busy waiting).
    """
    condition = threading.Condition()
    state = {"task_id": 0, "request": None}  # mutable container to avoid nonlocal

    def call(fn, *args, **kwargs):
        with condition:
            state["task_id"] += 1
            state["request"] = (fn, args, kwargs)  # keep only the latest
            condition.notify()  # wake the worker

    def worker():
        last_seen = 0
        while True:
            with condition:
                # Wait until there's a *new* task id (handles spurious wakeups too)
                while last_seen == state["task_id"]:
                    condition.wait()
                last_seen = state["task_id"]
                req = state["request"]

            # Execute outside the lock
            if req is None:
                continue
            fn, args, kwargs = req
            try:
                fn(*args, **kwargs)
            except Exception:
                logging.exception("Error in throttled dispatcher worker thread")

    call.worker_thread = threading.Thread(target=worker, daemon=True)
    call.worker_thread.start()
    return call
