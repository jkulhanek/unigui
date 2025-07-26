"""
In this file, we implement two different implementations of the HTTP server for the viewer.
The first implementation is a simple HTTP server using the built-in Python HTTP server.
The second implementation is a Flask server that provides a more feature-rich experience.
"""
import errno
import socket
import shutil
from functools import partial
from typing import cast, Any
import queue
import contextlib
import logging
import os
import struct
import json
import io
import threading
import numpy as np
from http.server import SimpleHTTPRequestHandler
from http.server import ThreadingHTTPServer
from ._proxy import cloudflared_tunnel
from ._websocket import httpserver_websocket_handler, ConnectionClosed
from ._static import get_palettes_js


logger = logging.getLogger("nerfbaselines.viewer")


class NotFound(Exception):
    pass


class BadRequest(Exception):
    pass


@contextlib.contextmanager
def _make_render_fn(request_queue, output_queue):
    output_queues = {}
    message_counter = threading.local()

    def render_fn(feedid, **kwargs):
        mid = getattr(message_counter, "counter", 0)
        message_counter.counter = mid + 1
        tid = threading.get_ident()
        feedid = f"{tid}-{mid}"

        if feedid not in output_queues:
            output_queues[feedid] = queue.Queue()
        try:
            request_queue.put({
                "feedid": feedid,
                **kwargs,
            })
            out = output_queues[feedid].get()
            out_type = out.pop("type")
            if out_type == "error":
                raise RuntimeError(out["error"])
            elif out_type == "end":
                raise SystemExit(0)
            return out["result"]
        finally:
            output_queues.pop(feedid)

    # Start queue multiplexer
    def _multiplex_queues(output_queue, output_queues):
        try:
            while True:
                out = output_queue.get()
                out_type = out.get("type")
                if out_type == "end":
                    for q in output_queues.values(): q.put(out)
                    break
                else:
                    feedid = out.pop("feedid")
                    assert feedid is not None
                    output_queues[feedid].put(out)
        except Exception as e:
            logging.exception(e)
            logging.error(e)

    multiplex_thread = threading.Thread(target=_multiplex_queues, args=(output_queue, output_queues), daemon=True)
    multiplex_thread.start()
    try:
        yield render_fn
    finally:
        output_queue.put({"type": "end"})
        multiplex_thread.join()


def write_dataset_pointcloud(file, points3D_xyz, points3D_rgb=None):
    from plyfile import PlyData, PlyElement

    # Check if points3D_xyz is a valid array
    if points3D_xyz is None or points3D_xyz.ndim != 2 or points3D_xyz.shape[1] != 3:
        raise ValueError("points3D_xyz must be a 2D array with shape [N, 3].")
    
    # Optional: Check if points3D_rgb is valid if provided
    if points3D_rgb is not None:
        if points3D_rgb.ndim != 2 or points3D_rgb.shape[1] != 3 or points3D_rgb.shape[0] != points3D_xyz.shape[0]:
            raise ValueError("points3D_rgb must be a 2D array with shape [N, 3] matching points3D_xyz.")

    # Create a structured array
    N = points3D_xyz.shape[0]
    dtype = [('x', 'f4'), ('y', 'f4'), ('z', 'f4')]
    if points3D_rgb is not None:
        dtype += [('red', 'u1'), ('green', 'u1'), ('blue', 'u1')]

    vertex_data = np.zeros(N, dtype=dtype)
    vertex_data['x'] = points3D_xyz[:, 0]
    vertex_data['y'] = points3D_xyz[:, 1]
    vertex_data['z'] = points3D_xyz[:, 2]

    if points3D_rgb is not None:
        vertex_data['red'] = points3D_rgb[:, 0]
        vertex_data['green'] = points3D_rgb[:, 1]
        vertex_data['blue'] = points3D_rgb[:, 2]

    # Create the PlyElement
    vertex_element = PlyElement.describe(vertex_data, "vertex")

    # Write to a PLY file in memory
    plydata = PlyData([vertex_element])
    plydata.write(file)


class ViewerBackend:
    def __init__(self, request_queue, output_queue):
        self._images_cache = {}
        self._render_fn = None
        self._stack = contextlib.ExitStack()
        self._request_queue = request_queue
        self._output_queue = output_queue

    def __enter__(self):
        self._stack.__enter__()
        self._render_fn = self._stack.enter_context(
            _make_render_fn(self._request_queue, self._output_queue))
        return self

    def __exit__(self, *args):
        self._stack.__exit__(*args)
        del args

    def notify_started(self, port):
        self._request_queue.put({
            "type": "start",
            "port": port,
            "thread_id": 0,
        })

    def get_info(self):
        return {}

    def create_public_url(self, port, accept_license_terms):
        if not accept_license_terms:
            return {
                "status": "error",
                "message": "License terms (https://www.cloudflare.com/website-terms/) must be accepted",
                "license_terms_url": "https://www.cloudflare.com/website-terms/"
            }
        local_url = f"http://localhost:{port}"
        public_url = self._stack.enter_context(cloudflared_tunnel(local_url, accept_license_terms=accept_license_terms))
        self._info["state"]["viewer_public_url"] = public_url
        return {"status": "ok", "public_url": public_url}

    def handle_render_websocket_message(self, data):
        thread = None
        try:
            assert isinstance(data, str)
            req = json.loads(data)
            thread = req.pop("thread")
            payload, mimetype = self.render(req)
            msg_bytes = json.dumps({
                "status": "ok", "thread": thread, "mimetype": mimetype
            }).encode("utf-8")
            message_length = len(msg_bytes)
            return struct.pack(f"!I", message_length) + msg_bytes + payload
        except Exception as e:
            logging.exception(e)
            return json.dumps({
                "status": "error", "message": str(e), "thread": thread
            })


def httpserver_json_errorhandler(fn):
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except Exception as e:
            out_data = {"status": "error", "message": str(e)}
            status = 500
            if isinstance(e, BadRequest):
                status = 400
            elif isinstance(e, NotFound):
                status = 404
            else:
                # We want to log all other exceptions
                logging.exception(e)
            self.send_response(status)
            out = json.dumps(out_data).encode("utf-8")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
    return wrapper


class ViewerRequestHandler(SimpleHTTPRequestHandler):
    def __init__(self, request, client_address, server_class, backend):
        self.backend = backend
        self.server_class = server_class
        static_directory = os.path.join(os.path.dirname(__file__), "static")
        self._templates = {}
        templates_directory = os.path.join(os.path.dirname(__file__), "static")
        with open(os.path.join(templates_directory, "index.html"), "r") as f:
            self._templates["index.html"] = f.read()
        super().__init__(request, client_address, server_class, directory=static_directory)

    def log_message(self, format, *args):
        if logger.isEnabledFor(logging.DEBUG):
            message = format % args
            logger.debug("%s - - [%s] %s" %
                         (self.address_string(),
                          self.log_date_time_string(),
                          message.translate(cast(Any, self)._control_char_table)))

    def list_directory(self, path):
        # Disabling directory listing
        del path
        self.send_error(404, "Not Found")
        return None

    @httpserver_json_errorhandler
    def _handle_index(self):
        html = self._templates["index.html"].replace("{{ data|safe }}", json.dumps(self.backend.get_info()))
        content = html.encode("utf-8")
        f = io.BytesIO()
        f.write(content)
        f.seek(0)

        self.send_response(200)
        self.send_header("Content-type", "text/html")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cross-Origin-Opener-Policy", "same-origin");
        self.send_header("Cross-Origin-Embedder-Policy", "require-corp");
        self.end_headers()
        return f

    @httpserver_json_errorhandler
    def _handle_palettes_js(self):
        output_bytes = get_palettes_js().encode("utf-8")
        self.send_response(200)
        self.send_header("Content-type", "application/javascript")
        self.send_header("Content-Length", str(len(output_bytes)))
        self.end_headers()
        self.wfile.write(output_bytes)

    @httpserver_json_errorhandler
    def _handle_dataset_cameras(self):
        output = self.backend.get_dataset(
            lambda split, idx, _: f"./dataset/images/{split}/{idx}.jpg",
            lambda split, idx, _: f"./dataset/images/{split}/{idx}.jpg?thumb=1")
        output_bytes = json.dumps(output).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-type", "application/json")
        self.send_header("Content-Length", str(len(output_bytes)))
        self.end_headers()
        self.wfile.write(output_bytes)

    @httpserver_json_errorhandler
    def _handle_dataset_pointcloud(self):
        with self.backend.get_dataset_pointcloud() as output:
            self.send_response(200)
            self.send_header("Content-type", "application/octet-stream")
            self.send_header("Content-Length", str(output.getbuffer().nbytes))
            self.end_headers()
            shutil.copyfileobj(output, self.wfile)

    def _get_query(self):
        query = {}
        if "?" not in self.path:
            return query
        query_string = self.path.split("?", 1)[-1]
        for part in query_string.split("&"):
            if "=" in part:
                k, v = part.split("=", 1)
                query[k] = v
        return query

    def send_header(self, keyword, value):
        if keyword == "Content-type" and value == "text/javascript":
            super().send_header("Cross-Origin-Opener-Policy", "same-origin")
            super().send_header("Cross-Origin-Embedder-Policy", "require-corp")
        return super().send_header(keyword, value)

    @httpserver_json_errorhandler
    def _handle_dataset_image(self, split, idx):
        query = self._get_query()
        req = {"thumb": query.get("thumb"), "split": split, "idx": idx}
        data, mimetype = self.backend.get_dataset_image(req)
        self.send_response(200)
        self.send_header("Content-type", mimetype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    @httpserver_json_errorhandler
    def _handle_create_public_url(self):
        query = self._get_query()
        accept_license_terms = query.get("accept_license_terms") == "yes"
        port = self.server_class.server_address[1]
        output = self.backend.create_public_url(port, accept_license_terms)
        output_bytes = json.dumps(output).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-type", "application/json")
        self.send_header("Content-Length", str(len(output_bytes)))
        self.end_headers()
        self.wfile.write(output_bytes)

    @httpserver_json_errorhandler
    def _handle_render_http(self):
        # Read input json
        try:
            content_length = int(self.headers.get("content-length", 0))
            req_bytes = self.rfile.read(content_length)
            req = json.loads(req_bytes)
        except Exception as e:
            logging.exception(e)
            raise BadRequest("Invalid JSON request")
        payload, mimetype = self.backend.render(req)
        self.send_response(200)
        self.send_header("Content-type", mimetype)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    @httpserver_websocket_handler
    def _handle_render_websocket(self, ws):
        try:
            while True:
                reqdata = ws.receive()
                out = self.backend.handle_render_websocket_message(reqdata)
                ws.send(out)
        except ConnectionClosed:
            pass
        except Exception as e:
            logging.exception(e)

    def send_head(self):
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        if path == "/":
            return self._handle_index()
        return super().send_head()

    def do_GET(self):
        path = self.path
        if "?" in path:
            path = self.path.split("?", 1)[0]
        if path == "/render-websocket":
            return self._handle_render_websocket()
        if path == "/dataset.json":
            return self._handle_dataset_cameras()
        if path == "/palettes.js":
            return self._handle_palettes_js()
        if path == "/dataset/pointcloud.ply":
            return self._handle_dataset_pointcloud()
        if path.startswith("/dataset/images/") and path.endswith(".jpg"):
            split = path[len("/dataset/images/"): -len(".jpg")]
            if "/" in split:
                split, idx = split.split("/", 1)
                try:
                    idx = int(idx)
                    return self._handle_dataset_image(split, idx)
                except Exception:
                    pass
        return super().do_GET()

    def do_POST(self):
        path = self.path
        if "?" in path:
            path = self.path.split("?", 1)[0]
        if path == "/create-public-url":
            return self._handle_create_public_url()
        if path == "/render":
            return self._handle_render_http()
        return self.send_error(404)


def run_simple_http_server(*args, host=None, port=None, verbose=False, **kwargs):
    if host is None or host == "" or host == "localhost":
        host = ""
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING)
    if port is None:
        port = 0

    class ThreadingHTTPServerWithBind(ThreadingHTTPServer):
        def server_bind(self):
            host, port = self.server_address
            for _ in range(100):
                try:
                    out = super().server_bind()
                    break
                except OSError as e:
                    if e.errno == errno.EADDRINUSE and port > 0:
                        port = port + 1
                        self.server_address = (host, port)
                        continue
                    raise
            else:
                raise RuntimeError("Could not find a free port")
            port = self.server_address[1]
            backend.notify_started(port)
            return out

    try:
        if ":" in host:
            ThreadingHTTPServer.address_family = socket.AF_INET6
        with ViewerBackend(*args, **kwargs) as backend, \
                ThreadingHTTPServerWithBind((host, port), partial(ViewerRequestHandler, backend=backend)) as server:
            port = server.server_address[1]
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except Exception as e:
        logging.exception(e)
