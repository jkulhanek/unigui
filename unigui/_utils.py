import logging
import threading



def make_async_throttled_dispatcher():
    lock = threading.Lock()
    condition = threading.Condition(lock)
    task_id = 0
    request = None

    def call(fn, *args, **kwargs):
        nonlocal task_id, request
        with lock:
            task_id += 1
            request = fn, args, kwargs
            condition.notify_all()

    def worker():
        current_task = next_task = task_id
        fn = args = kwargs = None
        while True:
            should_wait = False
            while current_task == next_task:
                with lock:
                    if should_wait:
                        condition.wait()
                    next_task = task_id
                    if request:
                        fn, args, kwargs = request
                should_wait = False
            current_task = next_task

            # We can now run the function
            try:
                fn(*args, **kwargs)
            except Exception:
                logging.exception("Error in throttled dispatcher worker thread")
    
    call.worker_thread = threading.Thread(target=worker, daemon=True)
    call.worker_thread.start()
    return call
