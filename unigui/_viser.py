import time
from functools import partial
import threading
import viser
import numpy as np

from ._viewmodel import bind, ViewModelProxy, computed_property, IgnoreUpdate, get_dependencies
from ._utils import make_sync_throttled_dispatcher
from . import _components as components


class SimpleContainer:
    def __init__(self, children):
        self._children = children
        self._visible = True

    @property
    def visible(self):
        return self._visible

    @visible.setter
    def visible(self, value):
        self._visible = value
        for child in self._children:
            child.visible = value

    def remove(self):
        while self._children:
            child = self._children.pop()
            child.remove()


def _bind_evaluate(model, binding):
    if isinstance(binding, bind):
        return binding(model)
    return binding


def _bind_onchange(model, binding, callback, apply=False):
    if not isinstance(binding, bind):
        # If not a binding, it is a simple value
        if apply:
            callback(model, binding)
        return
    old_value = binding(model)
    def _callback(*args):
        del args
        nonlocal old_value
        new_value = binding(model)
        if new_value != old_value:
            callback(model, new_value)
            old_value = new_value
    if apply:
        callback(model, old_value)
    model.onchange(_callback)


def _bitmap_as_numpy_array(bitmap):
    """Convert a bitmap to a numpy array."""
    size = bitmap.get_size()
    mv: memoryview = bitmap.get_bitmap_rgba_uint8()
    array = np.frombuffer(mv, dtype=np.uint8).reshape((size[1], size[0], 4))
    return array


def _get_field_visible_binding(gui_visible, field_gui):
    if field_gui is None or field_gui.visible is True:
        return gui_visible
    if field_gui.visible is False or gui_visible is False:
        return False
    if gui_visible is True:
        return field_gui.visible
    # The most complicated case of both visibilities being bindings
    bind.map((gui_visible, field_gui.visible), lambda v1, v2: v1 and v2)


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


class ViserGui:
    _component_handlers = {
        components.Button: lambda self: self.create_button,
        components.TextBox: lambda self: self.create_textbox,
        components.ColorPicker: lambda self: self.create_colorpicker,
        components.Label: lambda self: self.create_label,
        components.CheckBox: lambda self: self.create_checkbox,
        components.Slider: lambda self: self.create_slider,
        components.Dropdown: lambda self: self.create_dropdown,
        components.Field: lambda self: self.create_field,
        components.ControlPanel: lambda self: self.create_control_panel,
        components.Group: lambda self: self.create_group,
        components.Tabs: lambda self: self.create_tabs,
        components.Repeater: lambda self: self.create_repeater,
        components.HorizontalStack: lambda self: self.create_control_panel,
        components.VerticalStack: lambda self: self.create_control_panel,
    }

    @classmethod
    def _validate_all_components_handled(cls):
        for component in components.__all__:
            Component = getattr(components, component)
            if Component is components.Component:
                continue
            if Component not in cls._component_handlers:
                raise ValueError(f"Component {component} is not handled by the renderer.")

    def __init__(self, spec, model_factory):
        self._spec = spec
        self._model_factory = model_factory
        self.dpr = 2  # Viser uses a 2x device pixel ratio by default, it is not exposed in the API

    def create_root_component(self, handle, gui, model):
        if isinstance(gui, components.HorizontalStack):
            # HorizontalStack is a special case, handled by the server
            assert len(gui.children) <= 2, "HorizontalStack should have at most 2 children"
            control_panel_types = (components.ControlPanel, components.Tabs)
            controls_all = [x for x in gui.children if isinstance(x, control_panel_types)]
            main_all = [x for x in gui.children if not isinstance(x, control_panel_types)]
            assert len(controls_all) <= 1, "HorizontalStack should have at most 1 ControlPanel"
            assert len(main_all) <= 1, "HorizontalStack should have at most 1 main component"
            main_gui = main_all[0] if main_all else None
            control_panel_gui = controls_all[0] if controls_all else None
            children = []
            if control_panel_gui is not None:
                children.append(self.create_component(handle, control_panel_gui, model))
            if main_gui is not None:
                if isinstance(main_gui, components.MatplotlibFigure):
                    dispatch = make_sync_throttled_dispatcher()
                    figure_cache = {}

                    def render(*args, **kwargs):
                        del args, kwargs
                        import matplotlib.figure
                        import matplotlib.backends.backend_agg as backend_agg

                        with matplotlib.rc_context():
                            render_fn = _bind_evaluate(model, main_gui.render)
                            figure = None
                            if main_gui.render in figure_cache and figure_cache[main_gui.render][0] is render_fn:
                                figure = figure_cache.get(main_gui.render)[1]
                                figure.clear()
                            if render_fn:
                                figure = render_fn(model, figure)
                                figure_cache[main_gui.render] = (render_fn, figure)
                            else:
                                figure = matplotlib.figure.Figure()
                            canvas = backend_agg.FigureCanvasAgg(figure)
                            dpi = 100
                            w = handle.camera.image_width / self.dpr
                            h = handle.camera.image_height / self.dpr
                            canvas.figure.set_size_inches(w / dpi, h / dpi, forward=True)
                            canvas.figure.set_dpi(dpi)
                            canvas.draw()
                            mv = canvas.buffer_rgba()
                            array = np.frombuffer(mv, dtype=np.uint8).reshape(mv.shape)
                            handle.set_background_image(array)

                    # MatplotlibFigure is a special case, handled by the server
                    dispatch(render)
                    _bind_onchange(model, main_gui.render, partial(dispatch, render))
                    handle.camera.on_update(partial(dispatch, render))
                elif isinstance(main_gui, components.Image):
                    bitmap = _bind_evaluate(model, main_gui.bitmap)
                    if bitmap is not None:
                        handle.set_background_image(_bitmap_as_numpy_array(bitmap))
                    _bind_onchange(model, main_gui.bitmap, lambda _, v: handle.set_background_image(_bitmap_as_numpy_array(v)))

                    if isinstance(main_gui.size, bind) and main_gui.size.twoway:
                        # Bind the size to the handle
                        # TODO: The issue is that we cannot get it from Viser.
                        # For the moment, we just ensure the aspect ratio is correct.
                        prev_size = None

                        @handle.camera.on_update
                        def _(camera):
                            nonlocal prev_size
                            width, height = int(camera.image_width / self.dpr), int(camera.image_height / self.dpr)
                            size = (width, height)
                            if prev_size != size:
                                size = main_gui.size(model, size)
                                prev_size = size
                else:
                    raise TypeError(f"Unsupported main GUI type {type(main_gui)}")
            return SimpleContainer(children)
        else:
            return self.create_component(handle, gui, model)

    def create_component(self, handle, gui, model):
        handler = self._component_handlers.get(type(gui))
        if handler:
            return handler(self)(handle, gui, model)
        else:
            raise TypeError(f"Unsupported GUI type {type(gui)}")

    def create_button(self, handle, gui, model, field_gui=None):
        widget = handle.add_gui_button(
            label=_bind_evaluate(model, gui.label),
            disabled=_bind_evaluate(model, gui.disabled),
            hint=_bind_evaluate(model, field_gui.hint if field_gui else None) or "",
        )
        _bind_onchange(model, gui.label, lambda _, v: setattr(widget, 'label', v))
        _bind_onchange(model, gui.disabled, lambda _, v: setattr(widget, 'disabled', v))
        if field_gui:
            _bind_onchange(model, field_gui.hint, lambda _, v: setattr(widget, 'hint', v))
        _bind_onchange(model,
                       _get_field_visible_binding(gui.visible, field_gui),
                       lambda _, v: setattr(widget, 'visible', v), apply=True)
        if gui.onclick:
            def handle_clicked(*args, **kwargs):
                del args, kwargs
                callback = _bind_evaluate(model, gui.onclick)
                if callback:
                    callback(model)
            widget.on_click(handle_clicked)
        return widget

    def create_colorpicker(self, handle, gui, model, field_gui=None):
        def color_to_html(color):
            if not color: return ""
            return "#{:02x}{:02x}{:02x}".format(*color)
        def html_to_color(html):
            if html.startswith('#'):
                html = html[1:]
            return tuple(int(html[i:i+2], 16) for i in (0, 2, 4))

        widget = handle.add_gui_rgb(
            initial_value=html_to_color(_bind_evaluate(model, gui.value)),
            disabled=_bind_evaluate(model, gui.disabled),
            label=_bind_evaluate(model, field_gui.label if field_gui else None) or "",
            hint=_bind_evaluate(model, field_gui.hint if field_gui else None) or "",
        )
        _bind_onchange(model, gui.value, lambda _, v: setattr(widget, 'value', html_to_color(v)))
        _bind_onchange(model, gui.disabled, lambda _, v: setattr(widget, 'disabled', v))
        if field_gui:
            _bind_onchange(model, field_gui.label, lambda _, v: setattr(widget, 'label', v))
            _bind_onchange(model, field_gui.hint, lambda _, v: setattr(widget, 'hint', v))
        _bind_onchange(model,
                       _get_field_visible_binding(gui.visible, field_gui),
                       lambda _, v: setattr(widget, 'visible', v), apply=True)

        # Bind back the value
        if isinstance(gui.value, bind) and gui.value.twoway:
            def onchange(*args, **kwargs):
                del args, kwargs
                value = widget.value
                if html_to_color(gui.value(model)) != value:
                    gui.value(model, color_to_html(value))
            widget.on_update(onchange)
        return widget

    def create_textbox(self, handle, gui, model, field_gui=None):
        widget = handle.add_gui_text(
            initial_value=_bind_evaluate(model, gui.text),
            disabled=_bind_evaluate(model, gui.disabled),
            label=_bind_evaluate(model, field_gui.label if field_gui else None) or "",
            hint=_bind_evaluate(model, field_gui.hint if field_gui else None) or "",
        )
        _bind_onchange(model, gui.text, lambda _, v: setattr(widget, 'value', v))
        _bind_onchange(model, gui.disabled, lambda _, v: setattr(widget, 'disabled', v))
        if field_gui:
            _bind_onchange(model, field_gui.label, lambda _, v: setattr(widget, 'label', v))
            _bind_onchange(model, field_gui.hint, lambda _, v: setattr(widget, 'hint', v))
        _bind_onchange(model,
                       _get_field_visible_binding(gui.visible, field_gui),
                       lambda _, v: setattr(widget, 'visible', v), apply=True)

        # Bind back the value
        if isinstance(gui.text, bind) and gui.text.twoway:
            def onchange(*args, **kwargs):
                del args, kwargs
                value = widget.value
                if gui.text(model) != value:
                    gui.text(model, value)
            widget.on_update(onchange)
        return widget

    def create_label(self, handle, gui, model):
        widget = handle.add_gui_markdown(
            content=_bind_evaluate(model, gui.text),
        )
        _bind_onchange(model, gui.text, lambda _, v: setattr(widget, 'content', v))
        _bind_onchange(model, gui.visible, lambda _, v: setattr(widget, 'visible', v), apply=True)
        return widget

    def create_checkbox(self, handle, gui, model, field_gui=None):
        widget = handle.add_gui_checkbox(
            label=_bind_evaluate(model, field_gui.label if field_gui else None) or "",
            hint=_bind_evaluate(model, field_gui.hint if field_gui else None) or "",
            initial_value=_bind_evaluate(model, gui.checked),
            disabled=_bind_evaluate(model, gui.disabled),
        )
        _bind_onchange(model, gui.checked, lambda _, v: setattr(widget, 'value', v))
        _bind_onchange(model, gui.disabled, lambda _, v: setattr(widget, 'disabled', v))
        if field_gui:
            _bind_onchange(model, field_gui.label, lambda _, v: widget.setText(v))
            _bind_onchange(model, field_gui.hint, lambda _, v: widget.setToolTip(v))
        _bind_onchange(model,
                       _get_field_visible_binding(gui.visible, field_gui),
                       lambda _, v: setattr(widget, 'visible', v), apply=True)
        if isinstance(gui.checked, bind) and gui.checked.twoway:
            # Bind back the value
            def onchange(*args, **kwargs):
                del args, kwargs
                value = widget.value
                if gui.checked(model) != value:
                    gui.checked(model, value)
            widget.on_update(onchange)
        return widget

    def create_repeater(self, handle, gui, model):
        children = []
        # base_order = viser._gui_api._global_order_counter
        current_order = viser._gui_api._global_order_counter
        viser._gui_api._global_order_counter += 5000
        container_id = handle._get_container_uuid()

        def update_items(_, v):
            nonlocal current_order
            del v
            items = _bind_evaluate(model, gui.items) or []
            backup_container_id = handle._get_container_uuid()
            backup_counter = viser._gui_api._global_order_counter
            try:
                viser._gui_api._global_order_counter = current_order
                handle._set_container_uuid(container_id)
                for index, _ in enumerate(items):
                    if index < len(children):
                        children[index].visible = True
                    else:
                            item_model = make_viewmodel_item_proxy(model, gui.items, index)
                            component = self.create_component(handle, gui.template, item_model)
                            children.append(component)
                for i in range(len(items), len(children)):
                    children[i].visible = False
            finally:
                current_order = viser._gui_api._global_order_counter
                viser._gui_api._global_order_counter = backup_counter
                handle._set_container_uuid(backup_container_id)
        _bind_onchange(model, gui.items, update_items, apply=True)
        return SimpleContainer(children)

    def create_slider(self, handle, gui, model, field_gui=None):
        widget = handle.add_gui_slider(
            min=_bind_evaluate(model, gui.min),
            max=_bind_evaluate(model, gui.max),
            step=1,  # TODO:...
            initial_value=_bind_evaluate(model, gui.value),
            disabled=_bind_evaluate(model, gui.disabled),
            label=_bind_evaluate(model, field_gui.label if field_gui else None) or "",
            hint=_bind_evaluate(model, field_gui.hint if field_gui else None) or "",
        )
        _bind_onchange(model, gui.min, lambda _, v: setattr(widget, 'min', v))
        _bind_onchange(model, gui.min, lambda _, v: setattr(widget, 'max', v))
        _bind_onchange(model, gui.value, lambda _, v: setattr(widget, 'value', v))
        _bind_onchange(model, gui.disabled, lambda _, v: setattr(widget, 'disabled', v))

        if field_gui:
            _bind_onchange(model, field_gui.label, lambda _, v: setattr(widget, 'label', v))
            _bind_onchange(model, field_gui.hint, lambda _, v: setattr(widget, 'hint', v))
        _bind_onchange(model,
                       _get_field_visible_binding(gui.visible, field_gui),
                       lambda _, v: setattr(widget, 'visible', v), apply=True)

        if isinstance(gui.value, bind) and gui.value.twoway:
            # Bind back the value
            def onchange(*args, **kwargs):
                del args, kwargs
                value = widget.value
                if gui.value(model) != value:
                    gui.value(model, value)
            widget.on_update(onchange)
        return widget

    def create_dropdown(self, handle, gui, model, field_gui=None):
        widget = handle.add_gui_dropdown(
            options=_bind_evaluate(model, gui.options),
            initial_value=_bind_evaluate(model, gui.value),
            disabled=_bind_evaluate(model, gui.disabled),
            label=_bind_evaluate(model, field_gui.label if field_gui else None) or "",
            hint=_bind_evaluate(model, field_gui.hint if field_gui else None) or "",
        )
        _bind_onchange(model, gui.options, lambda _, v: setattr(widget, 'options', v))
        _bind_onchange(model, gui.disabled, lambda _, v: setattr(widget, 'disabled', v))
        _bind_onchange(model, gui.value, lambda _, v: setattr(widget, 'value', v))
        if field_gui:
            _bind_onchange(model, field_gui.label, lambda _, v: setattr(widget, 'label', v))
            _bind_onchange(model, field_gui.hint, lambda _, v: setattr(widget, 'hint', v))
        _bind_onchange(model,
                       _get_field_visible_binding(gui.visible, field_gui),
                       lambda _, v: setattr(widget, 'visible', v), apply=True)
        if isinstance(gui.value, bind) and gui.value.twoway:
            # Bind back the value
            def onchange(*args, **kwargs):
                del args, kwargs
                value = widget.value
                if gui.value(model) != value:
                    gui.value(model, value)
            widget.on_update(onchange)
        return widget

    def create_field(self, handle, gui, model):
        gui_input = gui.input
        # Replace HStack of slider and textbox with simple slider
        if (
            isinstance(gui_input, components.HorizontalStack) and
            len(gui_input.children) == 2 and
            isinstance(gui_input.children[0], components.Slider) and
            isinstance(gui_input.children[1], components.TextBox) and
            gui_input.children[0].value == gui_input.children[1].text
        ):
            gui_input = gui_input.children[0]

        handler = self._component_handlers.get(type(gui_input))
        if handler:
            return handler(self)(handle, gui_input, model, gui)
        else:
            raise TypeError(f"Unsupported GUI type {type(gui.input)}")

    def create_control_panel(self, handle, gui, model):
        children = []
        for child in gui.children:
            if isinstance(child, components.Field):
                # Fields are handled by create_field
                children.append(self.create_field(handle, child, model))
            else:
                children.append(self.create_component(handle, child, model))
        return SimpleContainer(children)

    def create_group(self, handle, gui, model):
        widget = handle.add_gui_folder(
            label=_bind_evaluate(model, gui.label),
        )
        _bind_onchange(model, gui.label, lambda _, v: setattr(widget, 'label', v))
        with widget:
            for child in gui.children:
                self.create_component(handle, child, model)
        return widget

    def create_tabs(self, handle, gui, model):
        group = handle.gui.add_tab_group()
        for tab in gui.children:
            if not isinstance(tab, components.Tab):
                raise TypeError(f"Expected Tab, got {type(tab)}")
            with group.add_tab(
                label=_bind_evaluate(model, tab.label),
            ) as widget:
                _bind_onchange(model, tab.label, lambda _, v: setattr(widget, 'label', v))
                for child in tab.children:
                    self.create_component(handle, child, model)

    def __enter__(self):
        self._server = viser.ViserServer()

        @self._server.on_client_connect
        def _(handle):
            model = self._model_factory()
            self.create_root_component(handle, self._spec, model)

        print("http://localhost:8080")
        return self

    def run(self):
        while True:
            time.sleep(1)

    def __exit__(self, exc_type, exc_value, traceback):
        del exc_type, exc_value, traceback
        self.close()

    def close(self):
        if self._server is not None:
            print("Stopping Viser server...")
            self._server.stop()
            self._server = None

# Validate all components are handled
# TODO: Add
# ViserGui._validate_all_components_handled()
