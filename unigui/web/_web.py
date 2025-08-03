# TODO: safe thread and process handling
import traceback
import html
import weakref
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


def _make_attrs_string(model, map_value, attrs, data_bind_attrs=None):
    out = ""
    attrs_val = [(key, _bind_evaluate(model, value)) for key, value in attrs.items() if value is not None]
    data_bind = _get_data_bind(attrs if data_bind_attrs is None else data_bind_attrs)
    if data_bind:
        attrs_val.append(("data-bind", data_bind))

    data_init = {}
    for key, value in attrs_val:
        if value is None:
            continue
        if key == "disabled":
            if value:
                out += f' {key}'
        elif isinstance(value, bool):
            out += f' {key}="{str(value).lower()}"'
        elif isinstance(value, (int, float, str)):
            out += f' {key}="{html.escape(str(value))}"'
        else:
            # E.g. callbacks, etc.
            if not isinstance(attrs.get(key), bind):
                # For bindings the value will be fixed automatically
                data_init[key] = value
    if data_init:
        data_init_str = '{' + ','.join(f'"{k}":{map_value(v)}' for k, v in data_init.items()) + '}'
        out += f' data-init="{html.escape(data_init_str)}"'
    return out


def create_button(gui, model, create_component, map_value):
    del create_component  # Unused in this function
    attrs_string = _make_attrs_string(model, map_value, {
        "html": gui.label,
        "disabled": gui.disabled,
        "onclick": gui.onclick,
    })
    return f"""<button {attrs_string}>{_bind_evaluate(model, gui.label)}</button>"""


def create_textbox(gui, model, create_component, map_value):
    del create_component  # Unused in this function
    attrs_string = _make_attrs_string(model, map_value, {
        "value": gui.text,
        "disabled": gui.disabled,
    })
    # Add attribute bindings
    html = f"""<input type="text"{attrs_string} />"""
    return html

def create_label(gui, model, create_component, map_value):
    del create_component  # Unused in this function
    attrs_string = _make_attrs_string(model, map_value, {}, {
        "html": gui.text,
    })
    return f"""<span{attrs_string}>{_bind_evaluate(model, gui.text)}</span>"""


def create_checkbox(gui, model, create_component, map_value):
    del create_component  # Unused in this function
    attrs_string = _make_attrs_string(model, map_value, {
        "checked": gui.checked,
        "disabled": gui.disabled,
    })
    html = f"""<input type="checkbox"{attrs_string} />"""
    if gui.label:
        attrs_string = _make_attrs_string(model, map_value, {}, {
            "html": gui.label,
        })
        html += f" <label{attrs_string}>{_bind_evaluate(model, gui.label)}</label>"
    return html


def create_slider(gui, model, create_component, map_value):
    del create_component  # Unused in this function
    attrs_string = _make_attrs_string(model, map_value, {
        "value": gui.value,
        "min": gui.min,
        "max": gui.max,
        "disabled": gui.disabled,
    })
    html = f"""<input type="range"{attrs_string} />"""
    return html


def create_dropdown(gui, model, create_component, map_value):
    del create_component  # Unused in this function
    attrs_string = _make_attrs_string(model, map_value, {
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


def create_field(gui, model, create_component, map_value):
    attrs_string = _make_attrs_string(model, map_value, {}, {
        "html": gui.label,
    })
    component_html = create_component(gui.input, model, map_value)
    html = f"<label{attrs_string}>{_bind_evaluate(model, gui.label)}</label>{component_html}"
    return html


def create_panel(gui, model, create_component, map_value):
    html = '<div class="panel">'
    for child in gui.children:
        component = create_component(child, model, map_value)
        if not isinstance(child, (components.Panel, components.Group)):
            component = f'<div class="row">{component}</div>'
        html += component
    html += '</div>'
    return html


def create_group(gui, model, create_component, map_value):
    attrs_string = _make_attrs_string(model, map_value, {}, {
        "html": gui.label,
    })
    html = f'<fieldset><legend{attrs_string}>{_bind_evaluate(model, gui.label)}</legend>'
    for child in gui.children:
        html += f'<div class="row">{create_component(child, model, map_value)}</div>'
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



def _make_index_html(spec, model, client_id, map_value):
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

    def create_component(gui, model, map_value):
        handler = _component_handlers.get(type(gui))
        if handler:
            return handler(gui, model, create_component, map_value)
        else:
            raise TypeError(f"Unsupported GUI type {type(gui)}")

    component = create_component(spec, model, map_value)
    initial_state = "{" + ','.join(
        f'"{key}":{map_value(value)}' for key, value in model.flatten().items()
    ) + "}"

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
window.clientId = """ + json.dumps(client_id) + """;
</script>
<script src="./gui.js"></script>
<script>
window.model.build(""" + initial_state + """);
</script>
</main>
</body>
</html>"""


class ClientPool:
    def __init__(self, model_factory):
        self._model_factory = model_factory
        self._clients = {}
        self._client_counter = 0
        self._callbacks = weakref.WeakValueDictionary()
        # _client_objects holds strong references to prevent GC
        self._client_objects = {}

    def _map_value(self, client_id, value):
        del client_id
        if isinstance(value, setter_callback):
            vstr = to_js(_ast_bind_model(value.setter_ast))
        elif callable(value):
            # TODO: handle callbacks
            print("registering ", id(value))
            if id(value) not in self._callbacks:
                self._callbacks[id(value)] = value
                def _finalize(id):
                    print(f'deleting callback {id}')
                    self._callbacks.pop(id, None)
                weakref.finalize(value, _finalize, id(value))
            # Register the object to prevent garbage collection
            self._client_objects[id(value)] = value
            vstr = f"new RemoteCall({id(value)})"
        else:
            vstr = json.dumps(value, ensure_ascii=False)
        return vstr

    def _unmap_changes(self, client_id, changes):
        del client_id
        return changes

    def new_client(self):
        client_id = self._client_counter
        self._client_counter += 1
        model = self._model_factory()
        output_queue = multiprocessing.Queue()
        self._clients[client_id] = {
            "output_queue": output_queue,
            "model": model,
            "callbacks": {},
        }
        map_value = partial(self._map_value, client_id)
        model.onchange(lambda changes: output_queue.put({
            "type": "update",
            "changes": ("{"+",".join(
                f'"{k}":{map_value(v)}' for k, v in changes.items()
            ) + "}")
        }))
        return client_id, model, map_value

    def send_update(self, client_id, changes):
        if client_id not in self._clients:
            raise NotFound(f"Client with ID {client_id} not found")
        client = self._clients[client_id]
        client["model"].update(self._unmap_changes(client_id, changes))

    def dispatch_call(self, client_id, callback_id, args, return_thread=None):
        if client_id not in self._clients:
            raise NotFound(f"Client with ID {client_id} not found")
        client = self._clients[client_id]
        try:
            callback = self._callbacks.get(callback_id)
            if callback is None:
                raise NotFound(f"Callback with ID {callback_id} not found")
            output = {"result": callback(*args), "status": "success"}
        except Exception as e:
            logger.exception(f"Error in callback {callback_id} for client {client_id}: {e}", exc_info=True)
            output = {"error": str(e), "traceback": traceback.format_exc(), "status": "error"}
        if return_thread is not None:
            client["output_queue"].put({
                "type": "call_response",
                "callback_id": callback_id,
                "thread": return_thread,
                **output,
            })

    def delete_object(self, client_id, object_id):
        del client_id  # Unused in this function
        self._client_objects.pop(object_id, None)

    def try_get_update(self, client_id):
        if client_id not in self._clients:
            return None
        client = self._clients[client_id]
        try:
            return client["output_queue"].get(timeout=1)
        except queue.Empty:
            return None



class WebRequestHandler(SimpleHTTPRequestHandler):
    def __init__(self, request, client_address, server_class, spec, pool):
        self.server_class = server_class
        static_directory = os.path.join(os.path.dirname(__file__), "static")
        self._spec = spec
        self._pool = pool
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
        client_id, model, map_value = self._pool.new_client()
        html = _make_index_html(self._spec, model, client_id, map_value)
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

    @httpserver_websocket_handler
    def _handle_websocket(self, ws):
        try:
            reqdata = ws.receive()
            req = json.loads(reqdata)
            client_id = req["client_id"]

            def _thread():
                while True:
                    data = self._pool.try_get_update(client_id)
                    if not ws.connected:
                        break
                    if data:
                        ws.send(json.dumps(data, ensure_ascii=False))
            threading.Thread(target=_thread, daemon=True).start()
            while True:
                reqdata = ws.receive()
                req = json.loads(reqdata)
                if req.get("type") == "update":
                    self._pool.send_update(client_id, req["changes"])
                elif req.get("type") == "call":
                    self._pool.dispatch_call(client_id, req["callback_id"], req["args"], return_thread=req["thread"])
                elif req.get("type") == "callback":
                    self._pool.dispatch_call(client_id, req["callback_id"], [])
                elif req.get("type") == "garbage_collect":
                    for obj_id in req["deleted_ids"]:
                        self._pool.delete_object(client_id, obj_id)
                else:
                    raise BadRequest(f"Unknown request type: {req.get('type')}")
        except ConnectionClosed:
            pass
        except Exception as e:
            logging.exception(e)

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


def run_simple_http_server(handler, notification_queue, host=None, port=None):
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
            notification_queue.put({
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


class WebGui:
    def __init__(self, 
                 spec, 
                 model_factory,
                 host: str = "localhost",
                 port: Optional[int] = None):

        self._spec = spec
        self._model_factory = model_factory

        self._port = port

        # Prepare information
        self._process = None
        self._server_fn = run_simple_http_server
        self._host = host

        self._disable_model_change = [False]

    @property
    def port(self):
        return self._port

    def _run_backend(self):
        orig_port = self._port
        notification_queue = multiprocessing.Queue()
        pool = ClientPool(self._model_factory)
        self._process = threading.Thread(target=run_simple_http_server, args=(
            partial(WebRequestHandler, 
                    pool=pool,
                    spec=self._spec),
            notification_queue,
        ), kwargs=dict(
            host=self._host,
            port=self._port,
        ), daemon=True)
        self._process.start()

        # Wait for the viewer to start
        while self._process.is_alive():
            try:
                message = notification_queue.get(timeout=1)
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

        if orig_port != self._port and orig_port is not None and orig_port > 0:
            logger.warning(f"Port {orig_port} is already in use, using port {self._port} instead")
        # Log the viewer url
        logger.info(f"Viewer running at http://{self._get_hostname()}/")

    def _get_hostname(self):
        if ":" in self._host:
            return f"[{self._host}]:{self._port}"
        return f"{self._host}:{self._port}"

    def close(self):
        # Signal output queues to stop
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
