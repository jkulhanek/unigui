# TODO: safe thread and process handling
import struct
import base64
import traceback
import html
import weakref
import threading
import time
import queue
import multiprocessing
import json
import ast
import os
import socket
import errno
import logging
from functools import partial
from PIL import Image
import io
from typing import cast, Any, Optional
from http.server import SimpleHTTPRequestHandler
from http.server import ThreadingHTTPServer
from ._websocket import httpserver_websocket_handler, ConnectionClosed
from .. import _components as components
from .._viewmodel import bind, ViewModelProxy, computed_property, get_dependencies, IgnoreUpdate, pure
from .._utils import make_sync_throttled_dispatcher


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def _render_matplotlib_figure_wrapper(fn, cache):
    def inner(size):
        import matplotlib
        from matplotlib.backends import backend_agg
        import matplotlib.figure
        w, h = size
        dpi = 100
        figure = cache.get(_render_matplotlib_figure_wrapper)
        with matplotlib.rc_context():
            if figure is not None: figure.clear()
            figure = fn(figure)
            cache[_render_matplotlib_figure_wrapper] = figure

            canvas = backend_agg.FigureCanvasAgg(figure)
            canvas.figure.set_size_inches(w / dpi, h / dpi, forward=True)
            canvas.figure.set_dpi(dpi)
            canvas.draw()

            # Return a bitmap object that can be used in the GUI
            format = "png"
            output = io.BytesIO()
            canvas.figure.savefig(output, format=format, dpi=dpi,
                                  facecolor=canvas.figure.get_facecolor())
            output.name = f"figure.{format}"
            output.seek(0)
            if format == "png":
                mimetype = "image/png"
            elif format == "svg":
                mimetype = "image/svg+xml"
            elif format == "jpg" or format == "jpeg":
                mimetype = "image/jpeg"
            else:
                mimetype = "application/octet-stream"
            return {
                "mime": mimetype,
                "data": output,
            }
    return inner

_wrappers = {
    "render_matplotlib_figure": _render_matplotlib_figure_wrapper,
}


class NotFound(Exception):
    pass


class BadRequest(Exception):
    pass




class JSString(ast.AST):
    string: str



def to_js(node, names=None, function_context=False):
    names = names or []
    if function_context and isinstance(node, ast.If):
        if len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
            raise NotImplementedError("elif is not supported in function context")
        if len(node.orelse) > 1:
            raise NotImplementedError("else is not supported in function context")
        test = to_js(node.test, names)
        body = '\n'.join(to_js(stmt, names, function_context=True) for stmt in node.body)
        return f'if ({test}) {{\n{body}\n}}'
    if function_context and isinstance(node, ast.Expr):
        return to_js(node.value, names, function_context=True) + ';'
    if function_context and isinstance(node, ast.Assign):
        last_value = to_js(node.value, names)
        out = []
        for target_node in node.targets:
            if isinstance(target_node, ast.Name):
                target = target_node.id
                if target in names:
                    out.append(f'{target}={last_value};')
                else:
                    out.append(f'let {target}={to_js(node.value, names)};')
                    names.append(target)
            elif isinstance(target_node, ast.Tuple):
                targets = []
                for elt in target_node.elts:
                    if not isinstance(elt, ast.Name):
                        raise NotImplementedError("Only simple variable assignments are supported in function context")
                    targets.append(elt.id)
                    if elt.id not in names:
                        names.append(elt.id)
                target = ','.join(targets)
                out.append(f'let [{target}]={last_value};')
                names.extend(targets)
            else:
                raise NotImplementedError("Only simple variable assignments are supported in function context")
            last_value = target
        return "\n".join(out)

    if isinstance(node, ast.FunctionDef):
        args = ','.join(arg.arg for arg in node.args.args)
        names = names + [arg.arg for arg in node.args.args]
        body = []
        for stmt in node.body:
            body.append(to_js(stmt, names, function_context=True))
        body = '\n'.join(body)
        return f'function {node.name}({args}){{\n{body}\n}}'
    elif isinstance(node, ast.Lambda):
        args = ','.join(arg.arg for arg in node.args.args)
        names = names + [arg.arg for arg in node.args.args]
        return f'({args})=>({to_js(node.body, names)})'
    elif isinstance(node, JSString):
        return node.string
    elif isinstance(node, ast.Constant):
        return repr(node.value)
    elif isinstance(node, ast.Call):
        # Only some functions will be supported here
        if isinstance(node.func, ast.Name) and node.func.id == "print" and len(node.args) == 1:
            return f"console.log({to_js(node.args[0], names)})"
        if isinstance(node.func, ast.Name) and node.func.id in ("max", "min") and len(node.args) == 2:
            return f"Math.{node.func.id}({to_js(node.args[0], names)}, {to_js(node.args[1], names)})"
        if isinstance(node.func, ast.Name) and node.func.id == "int" and len(node.args) == 1:
            return f"Math.trunc({to_js(node.args[0], names)})"
        if isinstance(node.func, ast.Name) and node.func.id == "float" and len(node.args) == 1:
            return to_js(node.args[0], names)
        if isinstance(node.func, ast.Name) and node.func.id == "len" and len(node.args) == 1:
            return f"({to_js(node.args[0], names)}).length"
        if isinstance(node.func, ast.Name) and node.func.id == "setattr" and isinstance(node.args[1], ast.Constant):
            if len(node.args) != 3:
                raise ValueError("setattr requires exactly 3 arguments")
            obj = to_js(node.args[0], names)
            attr = node.args[1].value
            value = to_js(node.args[2], names)
            return f'{obj}.{attr}={value}'
        else:
            function = to_js(node.func, names, function_context=function_context)
            args = ','.join(to_js(arg, names) for arg in node.args)
            if node.keywords:
                raise NotImplementedError("Keyword arguments and *args/**kwargs are not supported")
            return f'{function}({args})'
    elif isinstance(node, ast.List):
        elts = ','.join(to_js(elt, names) for elt in node.elts)
        return f'[{elts}]'
    elif isinstance(node, ast.Name):
        if node.id in names:
            return node.id
        raise NameError(f"Name '{node.id}' is not defined in the current context.")
    elif isinstance(node, ast.UnaryOp):
        operand = to_js(node.operand, names)
        if isinstance(node.op, ast.Not):
            return f'!({operand})'
        elif isinstance(node.op, ast.USub):
            return f'-({operand})'
        elif isinstance(node.op, ast.UAdd):
            return f'+({operand})'
        else:
            raise TypeError(f"Unsupported unary operator: {ast.dump(node.op)}")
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
    elif isinstance(node, ast.Compare):
        if len(node.ops) != 1 or len(node.comparators) != 1:
            raise NotImplementedError("Only single comparisons are supported")
        left = to_js(node.left, names)
        op = node.ops[0]
        right = to_js(node.comparators[0], names)
        if isinstance(op, ast.Eq):
            return f'{left}=={right}'
        elif isinstance(op, ast.NotEq):
            return f'{left}!={right}'
        elif isinstance(op, ast.Lt):
            return f'{left}<{right}'
        elif isinstance(op, ast.LtE):
            return f'{left}<={right}'
        elif isinstance(op, ast.Gt):
            return f'{left}>{right}'
        elif isinstance(op, ast.GtE):
            return f'{left}>={right}'
        else:
            raise TypeError(f"Unsupported comparison operator: {ast.dump(op)}")
    elif isinstance(node, ast.BinOp):
        left = to_js(node.left, names)
        right = to_js(node.right, names)
        if isinstance(node.op, ast.Add):
            return f'({left})+({right})'
        elif isinstance(node.op, ast.Sub):
            return f'({left})-({right})'
        elif isinstance(node.op, ast.Mult):
            return f'({left})*({right})'
        elif isinstance(node.op, ast.Div):
            return f'({left})/({right})'
        elif isinstance(node.op, ast.Mod):
            return f'({left})%({right})'
        elif isinstance(node.op, ast.Pow):
            return f'Math.pow({left}, {right})'
        elif isinstance(node.op, ast.BitOr):
            return f'({left})|({right})'
        else:
            raise TypeError(f"Unsupported binary operator: {ast.dump(node.op)}")
    elif isinstance(node, ast.Attribute):
        value = to_js(node.value, names)
        return f'{value}.{node.attr}'
    else:
        print(ast.dump(node))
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
    if not model: return None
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


def _make_attrs_string(model, map_value, attrs, data_bind_attrs=None):
    out = ""
    attrs_val = [(key, _bind_evaluate(model, value)) for key, value in attrs.items() if value is not None]
    data_bind = _get_data_bind(attrs if data_bind_attrs is None else data_bind_attrs)
    if data_bind:
        attrs_val.append(("data-bind", data_bind))

    def add_class(class_name):
        # Try find class attribute and append to it
        for i, (key, value) in enumerate(attrs_val):
            if key == "class":
                attrs_val[i] = (key, f"{value} {class_name}")
                return
        # If not found, add a new class attribute
        attrs_val.append(("class", class_name))

    data_init = {}
    for key, value in attrs_val:
        if value is None:
            continue
        if key == "disabled" or key == "checked":
            if value:
                out += f' {key}'
        elif key == "visible":
            if not value:
                add_class("hidden")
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
        data_init_str = '{' + ','.join(f'"{k}":{map_value(model, v)}' for k, v in data_init.items()) + '}'
        out += f' data-init="{html.escape(data_init_str)}"'
    return out


def create_button(gui, model, create_component, map_value):
    del create_component  # Unused in this function
    component_name = type(gui).__name__
    attrs_string = _make_attrs_string(model, map_value, {
        "html": gui.label,
        "disabled": gui.disabled,
        "onclick": gui.onclick,
        "visible": gui.visible,
        "data-component": component_name,
    })
    return f"""<button {attrs_string}>{_bind_evaluate(model, gui.label)}</button>"""


def create_colorpicker(gui, model, create_component, map_value):
    del create_component  # Unused in this function
    component_name = type(gui).__name__
    attrs_string = _make_attrs_string(model, map_value, {
        "type": "color",
        "value": gui.value,
        "disabled": gui.disabled,
        "visible": gui.visible,
    })
    # Add attribute bindings
    html = f"""<div data-component="{component_name}" class="input-wrapper"><input{attrs_string}/></div>"""
    return html


def create_textbox(gui, model, create_component, map_value):
    del create_component  # Unused in this function
    component_name = type(gui).__name__
    attrs_string = _make_attrs_string(model, map_value, {
        "value": gui.text,
        "disabled": gui.disabled,
        "visible": gui.visible,
    })
    # Add attribute bindings
    html = f"""<div data-component="{component_name}" class="input-wrapper"><input type="text"{attrs_string} /></div>"""
    return html

def create_label(gui, model, create_component, map_value):
    del create_component  # Unused in this function
    component_name = type(gui).__name__
    attrs_string = _make_attrs_string(model, map_value, {
        "visible": gui.visible,
        "data-component": component_name,
    }, {
        "html": gui.text,
        "visible": gui.visible,
    })
    return f"""<span{attrs_string}>{_bind_evaluate(model, gui.text)}</span>"""


def create_checkbox(gui, model, create_component, map_value):
    del create_component  # Unused in this function
    component_name = type(gui).__name__
    attrs_string = _make_attrs_string(model, map_value, {
        "checked": gui.checked,
        "disabled": gui.disabled,
    })
    html = f"""<input type="checkbox"{attrs_string} />"""
    if gui.label:
        attrs_string = _make_attrs_string(model, map_value, {}, {
            "html": gui.label,
        })
        html += f' <label{attrs_string}>{_bind_evaluate(model, gui.label)}</label>'
    html = f'<div data-component="{component_name}" class="checkbox"{_make_attrs_string(model, map_value, {"visible": gui.visible})}>{html}</div>'
    return html


def create_slider(gui, model, create_component, map_value):
    del create_component  # Unused in this function
    component_name = type(gui).__name__
    attrs_string = _make_attrs_string(model, map_value, {
        "value": gui.value,
        "min": gui.min,
        "max": gui.max,
        "disabled": gui.disabled,
        "visible": gui.visible,
    })
    html = f"""<div class="input-wrapper" data-component="{component_name}"><input type="range"{attrs_string} /></div>"""
    return html


def create_dropdown(gui, model, create_component, map_value):
    del create_component  # Unused in this function
    component_name = type(gui).__name__
    attrs_string = _make_attrs_string(model, map_value, {
        "disabled": gui.disabled,
    }, {
        "options": gui.options,
        "value": gui.value,
        "visible": gui.visible,
    })
    options = _bind_evaluate(model, gui.options)
    value = _bind_evaluate(model, gui.value)
    options_html = ''.join(
        f'<option value="{opt}" {"selected" if opt == value else ""}>{opt}</option>' for opt in options
    )
    return f"""<div class="input-wrapper" data-component="{component_name}"><select{attrs_string}>{options_html}</select></div>"""


def create_field(gui, model, create_component, map_value):
    component_name = type(gui).__name__
    label_attrs_string = _make_attrs_string(model, map_value, {}, {
        "html": gui.label,
    })
    attrs_string = _make_attrs_string(model, map_value, {
        "visible": gui.visible,
        "class": "field",
        "data-component": component_name,
    })
    component_html = create_component(gui.input, model, map_value)
    html = f'<div{attrs_string}><label{label_attrs_string}>{_bind_evaluate(model, gui.label)}</label>{component_html}</div>'
    return html


def create_control_panel(gui, model, create_component, map_value, attrs=None):
    component_name = type(gui).__name__
    attrs = attrs or {"class": "controls v-stack"}
    html = f'<div data-component="{component_name}" {_make_attrs_string(model, map_value, attrs)}>'
    for child in gui.children:
        component = create_component(child, model, map_value)
        html += component
    html += '</div>'
    return html


def create_vertical_stack(gui, model, create_component, map_value):
    component_name = type(gui).__name__
    html = f'<div class="v-stack" data-component="{component_name}">'
    for child in gui.children:
        component = create_component(child, model, map_value)
        html += component
    html += '</div>'
    return html


def create_horizontal_stack(gui, model, create_component, map_value):
    component_name = type(gui).__name__
    sizes = gui.sizes
    if not sizes:
        # Create default sizes
        fixed = [isinstance(x, (components.ControlPanel, components.Tabs)) for x in gui.children]
        if all(fixed):
            sizes = ['1fr'] * len(gui.children)
        else:
            sizes = ['45ch' if x else '1fr' for x in fixed]
    html = f'<div class="h-stack" data-component="{component_name}" style="grid-template-columns: {" ".join(sizes)}">'
    for child in gui.children:
        html += create_component(child, model, map_value)
    html += '</div>'
    return html


def create_group(gui, model, create_component, map_value):
    component_name = type(gui).__name__
    attrs_string = _make_attrs_string(model, map_value, {}, {
        "html": gui.label,
    })
    html = f'<div class="fieldset" data-component="{component_name}"><legend{attrs_string}>{_bind_evaluate(model, gui.label)}</legend><div class="controls">'
    for child in gui.children:
        html += create_component(child, model, map_value)
    html += '</div></div>'
    return html


def create_image(gui, model, create_component, map_value):
    component_name = type(gui).__name__
    attrs_string = _make_attrs_string(model, map_value, {
        "src": gui.bitmap,
        "size": gui.size if gui.size else None,
        "style": "object-fit: cover;width: 100%",
        "data-component": component_name,
    })
    return f'<img class="image"{attrs_string}/>'


def create_matplotlib_figure(gui, model, create_component, map_value):
    component_name = type(gui).__name__
    attrs_string = _make_attrs_string(model, map_value, {
        "render": gui.render,
        "style": "object-fit:fill;width: 100%",
        "data-component": component_name,
    })
    return f'<img class="image"{attrs_string}/>'


def create_viewport_3D(gui, model, create_component, map_value):
    component_name = type(gui).__name__
    attrs_string = _make_attrs_string(model, map_value, {
        "render_Viewport3D": gui.render,
        "style": "object-fit:fill;width: 100%",
        "data-component": component_name,
    })
    return f'<canvas class="viewport-3D"{attrs_string}/>'


def create_tabs(gui, model, create_component, map_value):
    component_name = type(gui).__name__
    html = f'<div class="tabs" data-component="{component_name}">'
    for i, tab in enumerate(gui.children):
        data_bind_str = None
        if isinstance(gui.selected, bind):
            checked_binding = gui.selected.map(lambda x, _i=i: x == _i)
            checked_getter_str = to_js(checked_binding.getter_ast)
            data_bind_str = '{checked:('+checked_getter_str+')'
            if gui.selected.twoway:
                setter_str = to_js(gui.selected.setter_ast)
                data_bind_str += ',value:{set:('+setter_str+')}'
            data_bind_str += '}'
        else:
            checked_binding = gui.selected == i
        attrs_str = _make_attrs_string(model, map_value, {
            "type": "radio",
            "name": f"tabs-{id(gui)}",
            "value": f"{i}",
            "id": f"tab-{id(gui)}-{i}",
            "checked": checked_binding,
            "data-bind": data_bind_str,
        }, {})
        html += f'<input {attrs_str} />'
    html += '<span class="tabs-header">'
    for i, tab in enumerate(gui.children):
        attrs_str = _make_attrs_string(model, map_value, {
            "html": tab.label,
        })
        # TODO: fix id in templated elements
        html += f'<label for="tab-{id(gui)}-{i}" class="tab-label"{attrs_str}>{_bind_evaluate(model, tab.label)}</label>'
    html += '</span>'
    for i, tab in enumerate(gui.children):
        html += '<div class="tab controls">'
        for child in tab.children:
            html += create_component(child, model, map_value)
        html += '</div>'
    html += '</div>'
    return html


def make_viewmodel_item_proxy(model, items_binding, index):
    class Proxy(ViewModelProxy):
        dependencies = get_dependencies(items_binding.getter_ast)
        def _getter(model):
            try:
                return items_binding(model)[index]
            except IndexError:
                raise IgnoreUpdate
        item = computed_property(_getter, dependencies=('items',))
        
        def update(self, changes):
            if "item" in changes:
                items = list(items_binding(model))
                items[index] = changes["item"]
                if items_binding._setter:
                    items_binding._setter(model, items)
                changes.pop("item", None)
            if changes:
                super().update(changes)
    return Proxy(model)


def create_repeater(gui, model, create_component, map_value):
    component_name = type(gui).__name__
    items = _bind_evaluate(model, gui.items)
    attrs = _make_attrs_string(model, map_value, {
        "class": "repeater",
        "data-component": component_name,
    }, {
        "items": gui.items
    })
    html = f'<div {attrs}>'
    html += f'<div data-bind-disable class="repeater-template">{create_component(gui.template, None, map_value)}</div>'
    for i, _ in enumerate(items):
        item_model = make_viewmodel_item_proxy(model, gui.items, i)
        component = f'<div data-bind-disable data-repeater-init class="repeater-item">{create_component(gui.template, item_model, map_value)}</div>'
        html += component
    html += '</div>'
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
        components.ColorPicker: create_colorpicker,
        components.Label: create_label,
        components.CheckBox: create_checkbox,
        components.Slider: create_slider,
        components.Dropdown: create_dropdown,
        components.Field: create_field,
        components.ControlPanel: create_control_panel,
        components.Group: create_group,
        components.VerticalStack: create_vertical_stack,
        components.HorizontalStack: create_horizontal_stack,
        components.Image: create_image,
        components.MatplotlibFigure: create_matplotlib_figure,
        components.Tabs: create_tabs,
        components.Repeater: create_repeater,
        components.Viewport3D: create_viewport_3D,
    }

    def create_component(gui, model, map_value):
        handler = _component_handlers.get(type(gui))
        if handler:
            return handler(gui, model, create_component, map_value)
        else:
            raise TypeError(f"Unsupported GUI type {type(gui)}")

    component = create_component(spec, model, map_value)
    initial_state = "{" + ','.join(
        f'"{key}":{map_value(model, value)}' for key, value in model.flatten().items()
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
<div class="notifications"></div>
<div class="show-menu-icon" data-action="show_menu" style="display:none" data-visible-if="!menu_visible">
  <i class="ti ti-menu-2"></i>
</div>
""" + component + """
<script>
// Range input styling
window.clientId = """ + json.dumps(client_id) + """;
</script>
<script src="./gui.js"></script>
<script>
window.gui.start({ initialChanges: """ + initial_state + """ });
</script>
</main>
</body>
</html>"""


class LocalRequestHandler:
    def __init__(self, client_id, spec, model, output_queue=None):
        self._client_id = client_id
        self._spec = spec
        self._model = model
        self._callbacks = weakref.WeakValueDictionary()
        # _client_objects holds strong references to prevent GC
        self._client_objects = {}

        self._throttled_changes = {}
        self._throttled_dispatcher = make_sync_throttled_dispatcher()

        self._output_queue = output_queue
        self._wrapper_cache = {}
        model.onchange(lambda _, changes: self._output_queue.put({
            "type": "update",
            "changes": ("{"+",".join(
                f'"{k}":{self._map_value(model, v)}' for k, v in changes.items()
            ) + "}")
        }))

    @property
    def output_queue(self):
        return self._output_queue

    def _map_value(self, model, value):
        if isinstance(value, pure):
            vstr = to_js(value.ast_node)
            print(vstr)
        elif callable(value):
            value_bound = partial(value, model)
            if id(value) not in self._callbacks:
                self._callbacks[id(value)] = value_bound
                def _finalize(id):
                    self._callbacks.pop(id, None)
                weakref.finalize(value, _finalize, id(value))
            # Register the object to prevent garbage collection
            self._client_objects[id(value)] = value_bound
            vstr = f"new RemoteCall({id(value)})"
        elif isinstance(value, components.Bitmap):
            size = value.get_size()
            bitmap = value.get_bitmap_rgba_uint8().tobytes()
            with Image.frombytes("RGBA", size, bitmap) as img:
                with io.BytesIO() as output:
                    img.save(output, format="PNG")
                    bitmap_b64 = base64.b64encode(output.getvalue()).decode("utf-8")
            vstr = f'"data:image/png;base64,{bitmap_b64}"'
        else:
            vstr = json.dumps(value, ensure_ascii=False)
        return vstr

    def _unmap_changes(self, changes):
        return changes

    def send_update(self, changes):
        self._throttled_changes.update(changes)
        def _update():
            if not self._throttled_changes:
                return
            # Send the changes to the model
            # We need to extract the changes atomically
            self._throttled_changes, _changes,  = {}, self._throttled_changes
            changes_to_send = self._unmap_changes(_changes)
            self._model.update(changes_to_send)
        self._throttled_dispatcher(_update)

    def dispatch_call(self, callback_id, args, return_thread=None, wrapper=None):
        try:
            callback = self._callbacks.get(callback_id)
            if callback is None:
                raise NotFound(f"Callback with ID {callback_id} not found")
            if wrapper is not None:
                callback = _wrappers.get(wrapper)(callback, self._wrapper_cache)
            output = {"result": callback(*args), "status": "success"}
        except Exception as e:
            logger.exception(f"Error in callback {callback_id} for client {self._client_id}: {e}", exc_info=True)
            output = {"error": str(e), "traceback": traceback.format_exc(), "status": "error"}
        if return_thread is not None:
            self._output_queue.put({
                "type": "call_response",
                "callback_id": callback_id,
                "thread": return_thread,
                **output,
            })

    def delete_object(self, object_id):
        self._client_objects.pop(object_id, None)

    def get_initial_html(self):
        html = _make_index_html(self._spec, self._model, self._client_id, self._map_value)
        return html

    def process(self, req):
        req_type = req.get("type")
        to_delete = req.get("deleted_ids")
        try:
            if req_type == "update":
                self.send_update(req["changes"])
            elif req_type == "call":
                self.dispatch_call(req["callback_id"], req["args"], return_thread=req["thread"], wrapper=req.get("wrapper"))
            elif req_type == "callback":
                self.dispatch_call(req["callback_id"], [])
            else:
                raise ValueError(f"Unknown request type: {req_type}")
        finally:
            if to_delete:
                for obj_id in to_delete:
                    self.delete_object(obj_id)


class LocalRequestHandlerThread(threading.Thread):
    def __init__(self, spec, model_factory, input_queue, output_queue):
        super().__init__()
        self._handlers = {}
        self._client_counter = 0
        self._lock = threading.Lock()
        self._spec = spec
        self._model_factory = model_factory
        self._input_queue = input_queue
        self._output_queue = output_queue

    def process(self, req):
        req_type = req.get("type")
        if req_type == "new_client":
            output_queue = req.get("output_queue")
            with self._lock:
                client_id = self._client_counter
                self._client_counter += 1
            model = self._model_factory()
            handler = LocalRequestHandler(client_id, self._spec, model, output_queue)
            self._handlers[client_id] = handler
            html = handler.get_initial_html()
            output_queue.put((html,))
            return
        elif req_type == "get_client":
            try:
                tmp_queue = req.get("output_queue")
                client_id = req.get("client_id")
                handler = self._handlers.get(client_id)
                if client_id is None or handler is None:
                    raise NotFound(f"Client with ID {client_id} not found")
                tmp_queue.put((handler.output_queue, None))
            except Exception as e:
                logging.exception(e)
                tmp_queue.put((None, e))
            return
        client_id = req.get("client_id")
        if client_id is None:
            raise BadRequest("Missing client_id in request")
        if client_id not in self._handlers:
            raise NotFound(f"Client with ID {client_id} not found")
        handler = self._handlers[client_id]
        handler.process(req)

    def run(self):
        while True:
            try:
                req = self._input_queue.get(timeout=1)
                if req is None:
                    break  # Exit signal
                self.process(req)
            except queue.Empty:
                continue
            except Exception as e:
                logging.exception(e)


class CustomJSONEncoder(json.JSONEncoder):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._buffers = None

    def default(self, obj):
        if isinstance(obj, io.IOBase):
            self._buffers.append(obj)
            return {
                "__buffer__": len(self._buffers) - 1,
            }
        return super().default(obj)

    def encode(self, o):
        # Override to ensure that non-ASCII characters are not escaped
        self._buffers = []
        json_out = super().encode(o)
        return json_out, self._buffers


class WebRequestHandler(SimpleHTTPRequestHandler):
    def __init__(self, request, client_address, server_class, input_queue, output_queue, manager):
        self.server_class = server_class
        static_directory = os.path.join(os.path.dirname(__file__), "static")
        self._input_queue = input_queue
        self._output_queue = output_queue
        self._manager = manager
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
        output_queue = self._manager.Queue()
        self._input_queue.put({
            "type": "new_client",
            "output_queue": output_queue,
        })
        html, = output_queue.get()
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
            temp_queue = self._manager.Queue()
            self._input_queue.put({
                "type": "get_client",
                "output_queue": temp_queue,
                "client_id": client_id,
            })
            output_queue, error = temp_queue.get()
            if error is not None:
                raise error
            del temp_queue

            def _thread():
                while True:
                    data = None
                    try:
                        data = output_queue.get(timeout=1)
                    except queue.Empty:
                        pass
                    if not ws.connected:
                        break
                    if data:
                        data, buffers = json.dumps(data, ensure_ascii=False, cls=CustomJSONEncoder)
                        if buffers:
                            header = struct.pack("!I"+"I"*(len(buffers)+1), len(buffers)+1, len(data), *(len(b.getbuffer()) for b in buffers)) 
                            ws.send(
                                header + data.encode("utf-8") + b''.join(b.read() for b in buffers)
                            )
                        else:
                            ws.send(data)
            threading.Thread(target=_thread, daemon=True).start()
            while True:
                reqdata = ws.receive()
                req = json.loads(reqdata)
                self._input_queue.put({
                    "client_id": client_id,
                    **req,
                })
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


def run_http_server(handler, notification_queue, host=None, port=None):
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
        self._server_fn = run_http_server
        self._host = host

        self._disable_model_change = [False]

    @property
    def port(self):
        return self._port

    def _run_backend(self):
        orig_port = self._port
        notification_queue = multiprocessing.Queue()
        self._manager = multiprocessing.Manager().__enter__()
        input_queue = self._manager.Queue()
        output_queue = self._manager.Queue()
        self._local_thread = LocalRequestHandlerThread(
            self._spec,
            self._model_factory,
            input_queue,
            output_queue
        )
        self._local_thread.start()
        self._process = threading.Thread(target=self._server_fn, args=(
            partial(WebRequestHandler, 
                    input_queue=input_queue,
                    output_queue=output_queue,
                    manager=self._manager),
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
        # Test is we can build a webpage
        # TODO: ...
        logger.info(f"Viewer running at http://{self._get_hostname()}/")

    def _get_hostname(self):
        if ":" in self._host:
            return f"[{self._host}]:{self._port}"
        return f"{self._host}:{self._port}"

    def run(self):
        while True:
            time.sleep(1)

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


