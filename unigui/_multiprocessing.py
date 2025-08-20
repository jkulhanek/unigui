import queue


class MainThreadCallback:
    """
    A class to handle callbacks in the main thread.
    """

    def __init__(self, callback):
        self._callback = callback
        self._request_queue = queue.Queue()

    def __call__(self, *args, **kwargs):
        """
        Add a request to the queue and waits for the main thread to process it.
        """
        response_queue = queue.Queue()
        self._request_queue.put((response_queue, args, kwargs))
        return response_queue.get()

    def update(self):
        """
        Process requests in the queue.

        Returns True if a request was processed, False if the queue was empty.
        """
        try:
            queue, args, kwargs = self._request_queue.get(block=False)
        except queue.Empty:
            return False
        output = self._callback(*args, **kwargs)
        # Put output to the response queue
        # Return True if the queue is empty after processing
        queue.put(output)
        return True
