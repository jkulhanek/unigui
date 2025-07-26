import io
import time
import queue
import math
import multiprocessing
import logging
import numpy as np
from PIL import Image
try:
    from typing import Optional
except ImportError:
    from typing_extensions import Optional
from ._httpserver import run_simple_http_server


class Server:
    def __init__(self, 
                 host: str = "localhost",
                 port: Optional[int] = None):
        self._request_queue = multiprocessing.Queue()
        self._output_queue = multiprocessing.Queue()
        self._port = port

        # Prepare information
        self._process = None
        self._server_fn = run_simple_http_server
        self._running = False
        self._host = host

    @property
    def port(self):
        return self._port

    def run(self):
        """
        Starts the update loop that continuously processes render tasks.
        The function will block until the viewer is closed by the user.
        """
        while True:
            self.update()

    def update(self) -> bool:
        """
        Performs a single render task from the queue.
        This function should be called within the train step function to update the viewer when rendering is available.

        Returns:
            bool: True if there are more tasks in the queue
        """
        if self._request_queue is None or self._output_queue is None:
            raise RuntimeError("Viewer is closed")
        req = self._request_queue.get()
        feedid = req.pop("feedid")
        try:
            frame = self._render(**req)
            self._output_queue.put({
                "type": "result",
                "feedid": feedid,
                "result": frame,
            })
        except Exception as e:
            logging.exception(e)
            self._output_queue.put({
                "type": "error",
                "feedid": feedid,
                "error": str(e),
                "exception": e
            })
        return not self._request_queue.empty()

    def _run_backend(self):
        orig_port = self._port
        assert self._request_queue is not None, "Request queue is not initialized"

        self._process = multiprocessing.Process(target=self._server_fn, args=(
            self._request_queue, 
            self._output_queue, 
        ), kwargs=dict(
            host=self._host,
            port=self._port,
        ), daemon=True)
        self._process.start()

        # Wait for the viewer to start
        while self._process.is_alive():
            try:
                message = self._request_queue.get(timeout=1)
                msg_type = message.get("type")
                if msg_type != "start":
                    logging.error(f"Unexpected message: {message}")
                    raise RuntimeError("Viewer backend process failed to start")
                self._port = message.get("port")
                break
            except queue.Empty:
                pass

        if self._process is None or not self._process.is_alive():
            raise RuntimeError("Viewer backend process failed to start")

        if orig_port != self._port and orig_port is not None and orig_port > 0:
            logging.warning(f"Port {orig_port} is already in use, using port {self._port} instead")
        # Log the viewer url
        logging.info(f"Viewer running at http://{self._get_hostname()}/")

    def _get_hostname(self):
        if ":" in self._host:
            return f"[{self._host}]:{self._port}"
        return f"{self._host}:{self._port}"

    def close(self):
        # Empty request queue
        if self._request_queue is not None:
            while not self._request_queue.empty(): self._request_queue.get()
            self._request_queue = None

        # Signal output queues to stop
        if self._output_queue is not None:
            self._output_queue.put({ "type": "end" })
            self._output_queue = None
        if self._process is not None:
            _start = time.time()
            while self._process.is_alive():
                if time.time() - _start > 5:
                    logging.error("Viewer process did not close in time")
                    break
            self._process.kill()
            self._process = None

    def __enter__(self):
        if self._process is None:
            self._run_backend()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        del exc_type, exc_value, traceback
        self.close()

    def show_in_notebook(self, width: str = "100%", height: str = "600"):
        google_colab_output = None
        try:
            from google.colab import output as google_colab_output  # type: ignore
        except Exception:
            pass
        if google_colab_output is not None:
            logging.debug("Running in Google Colab, returning port")
            google_colab_output.serve_kernel_port_as_iframe(self._port, width=width, height=height)
            return

        import IPython.display
        from IPython.display import display, HTML
        setattr(IPython.display, "_iframe_counter", 1+getattr(IPython.display, "_iframe_counter", 0))
        port = self._port
        iframe_id = f"nb-iframe-{IPython.display._iframe_counter}"  # type: ignore
        display(HTML(f"""
<iframe id="{iframe_id}" width="{width}" height="{height}" allowfullscreen src="http://{self._get_hostname()}/"></iframe>
<script>
(function () {{
const iframe = document.getElementById("{iframe_id}");
fetch("http://{self._get_hostname()}/").then(x => {{ 
  if (!x.ok) throw new Error("Cannot reach default address http://{self._get_hostname()}/"); 
}}).catch(() => {{
  fetch("/proxy/{port}/").then(x => {{ 
    if (!x.ok) throw new Error("Cannot reach proxy address /proxy/{port}/");
    iframe.setAttribute("src", "/proxy/{port}/");
  }}).catch(() => {{
    iframe.setAttribute("srcdoc", `<h1>Failed to load</h1><p>Please make sure the viewer is running. If you run Jupyter remotely, please install jupyter-proxy-server extension to enable port forwarding. VSCode jupyter notebooks currently require the port to be forwarded. Please forward port: {port}.</p>`);
 }});
}});
}})();
</script>
        """))
