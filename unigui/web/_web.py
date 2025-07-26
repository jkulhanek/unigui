# TODO: safe thread and process handling
import threading
import time
import queue
import multiprocessing
import copy
import json
import ast
import os
import socket
import errno
import logging
from functools import partial
import io
from typing import cast, Any, Optional
from http.server import SimpleHTTPRequestHandler
from http.server import ThreadingHTTPServer
from .._websocket import httpserver_websocket_handler, ConnectionClosed
from .. import _components as components
from .._viewmodel import bind, setter_callback


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
_JS_MODEL_NAME = "window.model"


class NotFound(Exception):
    pass


class BadRequest(Exception):
    pass




class JSString(ast.AST):
    string: str



def to_js(node, names=()):
    if isinstance(node, ast.Lambda):
        args = ','.join(arg.arg for arg in node.args.args)
        names = names + tuple(arg.arg for arg in node.args.args)
        return f'({args})=>({to_js(node.body, names)})'
    elif isinstance(node, JSString):
        return node.string
    elif isinstance(node, ast.Constant):
        return repr(node.value)
    elif isinstance(node, ast.Call):
        # Only some functions will be supported here
        if isinstance(node.func, ast.Name) and node.func.id == "setattr" and isinstance(node.args[1], ast.Constant):
            if len(node.args) != 3:
                raise ValueError("setattr requires exactly 3 arguments")
            obj = to_js(node.args[0], names)
            attr = node.args[1].value
            value = to_js(node.args[2], names)
            return f'{obj}.{attr}={value}'
        else:
            raise NotImplementedError(f"Unsupported function call: {ast.dump(node)}")
    elif isinstance(node, ast.Name):
        if node.id in names:
            return node.id
        raise NameError(f"Name '{node.id}' is not defined in the current context.")
    elif isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.Not):
            return f'!({to_js(node.operand, names)})'
        else:
            raise TypeError(f"Unsupported unary operation: {ast.dump(node)}")
    elif isinstance(node, ast.JoinedStr):
        parts = ["''"]
        for value in node.values:
            if isinstance(value, ast.Str):
                parts.append(repr(value.s))
            elif isinstance(value, ast.FormattedValue) and value.conversion == -1:
                parts.append(to_js(value.value, names))
            else:
                raise TypeError(f"Unsupported string part: {ast.dump(value)}")
        return '+'.join(parts)
    elif isinstance(node, ast.Attribute):
        value = to_js(node.value, names)
        return f'{value}.{node.attr}'
    else:
        raise TypeError(f"Failed to convert AST to JS: {node!r}")


def _js_bind(binding):
    getter_ast = binding.getter_ast
    getter_str = to_js(getter_ast)
    if binding.twoway:
        setter_ast = binding.setter_ast
        setter_str = to_js(setter_ast)
        out =  f'{{get:{getter_str},set:{setter_str}}}'
        return out
    return getter_str


def _js_escape(value):
    value = value.replace('\\', '\\\\')
    value = value.replace('"', '\\"')
    return value


def _bind_evaluate(model, binding):
    if isinstance(binding, bind):
        return binding(model)
    return binding


def _get_data_bind(bindings):
    out = []
    for key, value in bindings.items():
        if isinstance(value, bind):
            value = _js_bind(value)
            out.append(f"{key}:{value}")
    if not out:
        return None
    return f"{{{','.join(out)}}}"


def _ast_bind_model(setter_cb):
    model_arg_id = setter_cb.args.args[0].arg
    class Visitor(ast.NodeTransformer):
        def visit_Name(self, node):
            if isinstance(node.ctx, ast.Load) and node.id == model_arg_id:
                return JSString(string=_JS_MODEL_NAME)
            return node
    body = Visitor().visit(copy.deepcopy(setter_cb.body))
    new_lambda = ast.Lambda(
        args=ast.arguments(
            args=setter_cb.args.args[1:],
            vararg=setter_cb.args.vararg,
            kwonlyargs=setter_cb.args.kwonlyargs,
            posonlyargs=setter_cb.args.posonlyargs,
            kwarg=setter_cb.args.kwarg,
            defaults=[],
            kw_defaults=[],
        ),
        body=body
    )
    return ast.fix_missing_locations(new_lambda)


def _make_attrs_string(model, attrs, data_bind_attrs=None):
    out = ""
    attrs_str = [(key, _bind_evaluate(model, value)) for key, value in attrs.items() if value is not None]
    data_bind = _get_data_bind(attrs if data_bind_attrs is None else data_bind_attrs)
    if data_bind:
        attrs_str.append(("data-bind", data_bind))

    for key, value in attrs_str:
        if value is None:
            continue
        elif isinstance(value, setter_callback):
            out += f' {key}="{_js_escape(to_js(_ast_bind_model(value.setter_ast).body))}"'
        elif isinstance(value, bool):
            if value:
                out += f' {key}'
        else:
            out += f' {key}="{_js_escape(str(value))}"'
    return out


def create_button(gui, model, create_component):
    del create_component  # Unused in this function
    attrs_string = _make_attrs_string(model, {
        "html": gui.label,
        "disabled": gui.disabled,
        "onclick": gui.onclick,
    })
    return f"""<button {attrs_string}>{_bind_evaluate(model, gui.label)}</button>"""


def create_textbox(gui, model, create_component):
    del create_component  # Unused in this function
    attrs_string = _make_attrs_string(model, {
        "value": gui.text,
        "disabled": gui.disabled,
    })
    # Add attribute bindings
    html = f"""<input type="text"{attrs_string} />"""
    return html

def create_label(gui, model, create_component):
    del create_component  # Unused in this function
    attrs_string = _make_attrs_string(model, {}, {
        "html": gui.text,
    })
    return f"""<span{attrs_string}>{_bind_evaluate(model, gui.text)}</span>"""


def create_checkbox(gui, model, create_component):
    del create_component  # Unused in this function
    attrs_string = _make_attrs_string(model, {
        "checked": gui.checked,
        "disabled": gui.disabled,
    })
    html = f"""<input type="checkbox"{attrs_string} />"""
    if gui.label:
        attrs_string = _make_attrs_string(model, {}, {
            "html": gui.label,
        })
        html += f" <label{attrs_string}>{_bind_evaluate(model, gui.label)}</label>"
    return html


def create_slider(gui, model, create_component):
    del create_component  # Unused in this function
    attrs_string = _make_attrs_string(model, {
        "value": gui.value,
        "min": gui.min,
        "max": gui.max,
        "disabled": gui.disabled,
    })
    html = f"""<input type="range"{attrs_string} />"""
    return html


def create_dropdown(gui, model, create_component):
    del create_component  # Unused in this function
    attrs_string = _make_attrs_string(model, {
        "disabled": gui.disabled,
    }, {
        "options": gui.options,
        "value": gui.value,
    })
    options = _bind_evaluate(model, gui.options)
    value = _bind_evaluate(model, gui.value)
    options_html = ''.join(
        f'<option value="{opt}" {"selected" if opt == value else ""}>{opt}</option>' for opt in options
    )
    return f"""<select{attrs_string}>{options_html}</select>"""


def create_field(gui, model, create_component):
    attrs_string = _make_attrs_string(model, {}, {
        "html": gui.label,
    })
    component_html = create_component(gui.input, model)
    html = f"<label{attrs_string}>{_bind_evaluate(model, gui.label)}</label>{component_html}"
    return html


def create_panel(gui, model, create_component):
    html = '<div class="panel">'
    for child in gui.children:
        component = create_component(child, model)
        if not isinstance(child, (components.Panel, components.Group)):
            component = f'<div class="row">{component}</div>'
        html += component
    html += '</div>'
    return html


def create_group(gui, model, create_component):
    attrs_string = _make_attrs_string(model, {}, {
        "html": gui.label,
    })
    html = f'<fieldset><legend{attrs_string}>{_bind_evaluate(model, gui.label)}</legend>'
    for child in gui.children:
        html += f'<div class="row">{create_component(child, model)}</div>'
    html += '</fieldset>'
    return html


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


class WebRequestHandler(SimpleHTTPRequestHandler):
    def __init__(self, request, client_address, server_class, index_html, request_queue, output_queue):
        self.server_class = server_class
        static_directory = os.path.join(os.path.dirname(__file__), "static")
        self._index_html = index_html
        self._request_queue = request_queue
        self._output_queue = output_queue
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
        html = self._index_html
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
    def _handle_http_send(self):
        # Read input json
        try:
            content_length = int(self.headers.get("content-length", 0))
            req_bytes = self.rfile.read(content_length)
            req = json.loads(req_bytes)
        except Exception as e:
            logging.exception(e)
            raise BadRequest("Invalid JSON request")
        self._request_queue.put(req)
        payload = {"status": "ok"}
        payload = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    @httpserver_websocket_handler
    def _handle_websocket(self, ws):
        def _thread():
            while True:
                data = self._output_queue.get()
                if not data or not ws.connected:
                    break
                ws.send(json.dumps(data, ensure_ascii=False))
        threading.Thread(target=_thread, daemon=True).start()
        try:
            while True:
                reqdata = ws.receive()
                req = json.loads(reqdata)
                self._request_queue.put(req)
        except ConnectionClosed:
            pass
        except Exception as e:
            logging.exception(e)
        self._output_queue.put(None)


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

    def send_head(self):
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        if path == "/":
            return self._handle_index()
        return super().send_head()

    def do_GET(self):
        path = self.path
        if "?" in path:
            path = self.path.split("?", 1)[0]
        if path == "/websocket":
            return self._handle_websocket()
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
        if path == "/send":
            return self._handle_http_send()
        return self.send_error(404)


def run_simple_http_server(handler, request_queue, host=None, port=None, verbose=False, **kwargs):
    if host is None or host == "" or host == "localhost":
        host = ""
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
            request_queue.put({
                "type": "start",
                "port": port,
                "thread_id": 0,
            })
            return out

    try:
        if ":" in host:
            ThreadingHTTPServer.address_family = socket.AF_INET6
        with ThreadingHTTPServerWithBind((host, port), handler) as server:
            port = server.server_address[1]
            print(f"Serving on http://localhost:{port}/")
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except Exception as e:
        logger.exception(e)


class ReceivingThread(threading.Thread):
    def __init__(self, request_queue, model, disable_model_change_condition):
        super().__init__()
        self.request_queue = request_queue
        self.model = model
        self.daemon = True
        self._disable_model_change = disable_model_change_condition

    def _map_changes(self, changes):
        return changes

    def run(self):
        try:
            while True:
                try:
                    message = self.request_queue.get(timeout=1)
                    msg_type = message.get("type")
                    if msg_type == "end":
                        break
                    elif msg_type == "update":
                        changes = message.get("changes", {})
                        if changes:
                            mapped_changes = self._map_changes(changes)
                            try:
                                self._disable_model_change[0] = True
                                self.model.update(mapped_changes)
                            finally:
                                self._disable_model_change[0] = False
                except queue.Empty:
                    continue
        except Exception as e:
            logger.exception("Error in ConnectorThread: %s", e)
            self.output_queue.put({
                "type": "error",
                "error": str(e),
                "exception": e
            })


class WebGui:
    _component_handlers = {
        components.Button: create_button,
        components.TextBox: create_textbox,
        components.Label: create_label,
        components.CheckBox: create_checkbox,
        components.Slider: create_slider,
        components.Dropdown: create_dropdown,
        components.Field: create_field,
        components.Panel: create_panel,
        components.Group: create_group
    }

    @classmethod
    def _validate_all_components_handled(cls):
        for component in components.__all__:
            Component = getattr(components, component)
            if Component is components.Component:
                continue
            if Component not in cls._component_handlers:
                raise ValueError(f"Component {component} is not handled by the renderer.")

    def _map_changes(self, changes):
        out = {}
        for key, value in changes.items():
            if isinstance(value, setter_callback):
                out[key] = _ast_bind_model(value.setter_ast)
            elif callable(value):
                # TODO: handle callbacks
                out[key] = None
            else:
                out[key] = value
        return out

    def __init__(self, 
                 spec, 
                 model,
                 host: str = "localhost",
                 port: Optional[int] = None):

        self._spec = spec
        self._model = model
        self._static_html = self._make_webpage(self.create_component(spec, model), self._map_changes(model.flatten()))

        self._port = port

        # Prepare information
        self._process = None
        self._server_fn = run_simple_http_server
        self._host = host

        self._disable_model_change = [False]
        model.onchange(self._on_model_change)

    def _on_model_change(self, changes):
        if self._process is None or not self._process.is_alive():
            return
        if self._request_queue is None or self._output_queue is None:
            return
        if self._disable_model_change[0]:
            return
        changes = self._map_changes(changes)
        if not changes:
            return
        self._output_queue.put({
            "type": "update",
            "changes": changes,
        })

    def _make_webpage(self, component, initial_state):
        parts = []
        for k, v in initial_state.items():
            if isinstance(v, ast.Lambda):
                vstr = to_js(v)
            else:
                vstr = json.dumps(v, ensure_ascii=False)
            parts.append(f'"{k}": {vstr}')
        initial_state_js = "{" + ','.join(parts) + "}"
        return """<!DOCTYPE html>
<html lang="en">
<head>
  <title>NerfBaselines Viewer</title>
  <meta name="viewport" content="width=device-width, user-scalable=no, minimum-scale=1.0, maximum-scale=1.0">
  <link href="./styles.css" rel="stylesheet" />
  <link href="./third-party/tabler-icons.min.css" rel="stylesheet">
</head>
<body>
<main>
<div class="viewport"></div>
<div class="notifications"></div>
<div class="show-menu-icon" data-action="show_menu" style="display:none" data-visible-if="!menu_visible">
  <i class="ti ti-menu-2"></i>
</div>
<div class="controls" data-visible-if="menu_visible" data-visible-if="menu_visible">""" + component + """
</div>
<script>
// Range input styling
const rangeInputs = document.querySelectorAll('input[type="range"]')
function handleInputChange(e) {
  const { min, max, value } = e.target;
  let percentage = (1*max > 1*min) ? ((1*value - 1*min) * 100 / (1*max - 1*min)) : 0;
  e.target.style.backgroundSize = percentage + '% 100%'
}
rangeInputs.forEach(input => {
  input.addEventListener('input', handleInputChange);
  handleInputChange({target: input});
});
</script>
<script src="./gui.js"></script>
<script>
window.model.build(""" + initial_state_js + """);
</script>
</main>
</body>
</html>"""

    @classmethod
    def create_component(cls, gui, model):
        handler = cls._component_handlers.get(type(gui))
        if handler:
            return handler(gui, model, cls.create_component)
        else:
            raise TypeError(f"Unsupported GUI type {type(gui)}")

    @property
    def port(self):
        return self._port

    def _run_backend(self):
        orig_port = self._port
        self._request_queue = multiprocessing.Queue()
        self._output_queue = multiprocessing.Queue()
        self._messaging_thread = ReceivingThread(
            request_queue=self._request_queue,
            model=self._model,
            disable_model_change_condition=self._disable_model_change,
        )
        self._process = multiprocessing.Process(target=run_simple_http_server, args=(
            partial(WebRequestHandler, 
                    index_html=self._static_html,
                    request_queue=self._request_queue,
                    output_queue=self._output_queue),
            self._request_queue,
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
                    logger.error(f"Unexpected message: {message}")
                    raise RuntimeError("Viewer backend process failed to start")
                self._port = message.get("port")
                break
            except queue.Empty:
                pass

        if self._process is None or not self._process.is_alive():
            raise RuntimeError("Viewer backend process failed to start")

        self._messaging_thread.start()
        if not self._messaging_thread.is_alive():
            raise RuntimeError("Messaging thread failed to start")

        if orig_port != self._port and orig_port is not None and orig_port > 0:
            logger.warning(f"Port {orig_port} is already in use, using port {self._port} instead")
        # Log the viewer url
        logger.info(f"Viewer running at http://{self._get_hostname()}/")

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
                    logger.error("Viewer process did not close in time")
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
