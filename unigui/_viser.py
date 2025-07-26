import viser

from ._viewmodel import bind
from . import _components as components


def _bind_evaluate(model, binding):
    if isinstance(binding, bind):
        return binding(model)
    return binding


def _bind_onchange(model, binding, callback):
    if not isinstance(binding, bind):
        # If not a binding, it is a simple value
        return
    old_value = binding(model)
    def _callback(*args):
        del args
        nonlocal old_value
        new_value = binding(model)
        if new_value != old_value:
            callback(model, new_value)
            old_value = new_value
    model.onchange(_callback)


class ViserGui:
    _component_handlers = {
        components.Button: lambda self: self.create_button,
        components.TextBox: lambda self: self.create_textbox,
        components.Label: lambda self: self.create_label,
        components.CheckBox: lambda self: self.create_checkbox,
        components.Slider: lambda self: self.create_slider,
        components.Dropdown: lambda self: self.create_dropdown,
        components.Field: lambda self: self.create_field,
        components.Panel: lambda self: self.create_panel,
        components.Group: lambda self: self.create_group,
    }

    @classmethod
    def _validate_all_components_handled(cls):
        for component in components.__all__:
            Component = getattr(components, component)
            if Component is components.Component:
                continue
            if Component not in cls._component_handlers:
                raise ValueError(f"Component {component} is not handled by the renderer.")

    def __init__(self, spec, model):
        self._spec = spec
        self._model = model

    def create_component(self, gui):
        handler = self._component_handlers.get(type(gui))
        if handler:
            return handler(self)(gui)
        else:
            raise TypeError(f"Unsupported GUI type {type(gui)}")

    def create_button(self, gui, field_gui=None):
        widget = self._server.add_gui_button(
            label=_bind_evaluate(self._model, gui.label),
            disabled=_bind_evaluate(self._model, gui.disabled),
            hint=_bind_evaluate(self._model, field_gui.hint if field_gui else None) or "",
        )
        _bind_onchange(self._model, gui.label, lambda _, v: setattr(widget, 'label', v))
        _bind_onchange(self._model, gui.disabled, lambda _, v: setattr(widget, 'disabled', v))
        if field_gui:
            _bind_onchange(self._model, field_gui.hint, lambda _, v: setattr(widget, 'hint', v))
        if gui.onclick:
            def handle_clicked(*args, **kwargs):
                del args, kwargs
                callback = _bind_evaluate(self._model, gui.onclick)
                if callback:
                    callback()
            widget.on_click(handle_clicked)
        return widget

    def create_textbox(self, gui, field_gui=None):
        widget = self._server.add_gui_text(
            initial_value=_bind_evaluate(self._model, gui.text),
            disabled=_bind_evaluate(self._model, gui.disabled),
            label=_bind_evaluate(self._model, field_gui.label if field_gui else None) or "",
            hint=_bind_evaluate(self._model, field_gui.hint if field_gui else None) or "",
        )
        _bind_onchange(self._model, gui.text, lambda _, v: setattr(widget, 'value', v))
        _bind_onchange(self._model, gui.disabled, lambda _, v: setattr(widget, 'disabled', v))
        if field_gui:
            _bind_onchange(self._model, field_gui.label, lambda _, v: setattr(widget, 'label', v))
            _bind_onchange(self._model, field_gui.hint, lambda _, v: setattr(widget, 'hint', v))

        # Bind back the value
        if isinstance(gui.text, bind) and gui.text.twoway:
            def onchange(*args, **kwargs):
                del args, kwargs
                value = widget.value
                gui.text(self._model, value)
            widget.on_update(onchange)
        return widget

    def create_label(self, gui):
        widget = self._server.add_gui_markdown(
            content=_bind_evaluate(self._model, gui.text),
        )
        _bind_onchange(self._model, gui.text, lambda _, v: setattr(widget, 'content', v))
        return widget

    def create_checkbox(self, gui, field_gui=None):
        widget = self._server.add_gui_checkbox(
            label=_bind_evaluate(self._model, field_gui.label if field_gui else None) or "",
            hint=_bind_evaluate(self._model, field_gui.hint if field_gui else None) or "",
            initial_value=_bind_evaluate(self._model, gui.checked),
            disabled=_bind_evaluate(self._model, gui.disabled),
        )
        _bind_onchange(self._model, gui.checked, lambda _, v: setattr(widget, 'value', v))
        _bind_onchange(self._model, gui.disabled, lambda _, v: setattr(widget, 'disabled', v))
        if field_gui:
            _bind_onchange(self._model, field_gui.label, lambda _, v: widget.setText(v))
            _bind_onchange(self._model, field_gui.hint, lambda _, v: widget.setToolTip(v))
        if isinstance(gui.checked, bind) and gui.checked.twoway:
            # Bind back the value
            def onchange(*args, **kwargs):
                del args, kwargs
                value = widget.value
                gui.checked(self._model, value)
            widget.on_update(onchange)
        return widget

    def create_slider(self, gui, field_gui=None):
        widget = self._server.add_gui_slider(
            min=_bind_evaluate(self._model, gui.min),
            max=_bind_evaluate(self._model, gui.max),
            step=1,  # TODO:...
            initial_value=_bind_evaluate(self._model, gui.value),
            disabled=_bind_evaluate(self._model, gui.disabled),
            label=_bind_evaluate(self._model, field_gui.label if field_gui else None) or "",
            hint=_bind_evaluate(self._model, field_gui.hint if field_gui else None) or "",
        )
        _bind_onchange(self._model, gui.min, lambda _, v: setattr(widget, 'min', v))
        _bind_onchange(self._model, gui.min, lambda _, v: setattr(widget, 'max', v))
        _bind_onchange(self._model, gui.value, lambda _, v: setattr(widget, 'value', v))
        _bind_onchange(self._model, gui.disabled, lambda _, v: setattr(widget, 'disabled', v))

        if field_gui:
            _bind_onchange(self._model, field_gui.label, lambda _, v: setattr(widget, 'label', v))
            _bind_onchange(self._model, field_gui.hint, lambda _, v: setattr(widget, 'hint', v))

        if isinstance(gui.value, bind) and gui.value.twoway:
            # Bind back the value
            def onchange(*args, **kwargs):
                del args, kwargs
                value = widget.value
                gui.value(self._model, value)
            widget.on_update(onchange)
        return widget

    def create_dropdown(self, gui, field_gui=None):
        widget = self._server.add_gui_dropdown(
            options=_bind_evaluate(self._model, gui.options),
            initial_value=_bind_evaluate(self._model, gui.value),
            disabled=_bind_evaluate(self._model, gui.disabled),
            label=_bind_evaluate(self._model, field_gui.label if field_gui else None) or "",
            hint=_bind_evaluate(self._model, field_gui.hint if field_gui else None) or "",
        )
        _bind_onchange(self._model, gui.options, lambda _, v: setattr(widget, 'options', v))
        _bind_onchange(self._model, gui.disabled, lambda _, v: setattr(widget, 'disabled', v))
        _bind_onchange(self._model, gui.value, lambda _, v: setattr(widget, 'value', v))
        if field_gui:
            _bind_onchange(self._model, field_gui.label, lambda _, v: setattr(widget, 'label', v))
            _bind_onchange(self._model, field_gui.hint, lambda _, v: setattr(widget, 'hint', v))
        if isinstance(gui.value, bind) and gui.value.twoway:
            # Bind back the value
            def onchange(*args, **kwargs):
                del args, kwargs
                value = widget.value
                gui.value(self._model, value)
            widget.on_update(onchange)
        return widget

    def create_field(self, gui):
        handler = self._component_handlers.get(type(gui.input))
        if handler:
            return handler(self)(gui.input, gui)
        else:
            raise TypeError(f"Unsupported GUI type {type(gui)}")

    def create_panel(self, gui):
        for child in gui.children:
            self.create_component(child)
        return None

    def create_group(self, gui):
        widget = self._server.add_gui_folder(
            label=_bind_evaluate(self._model, gui.label),
        )
        _bind_onchange(self._model, gui.label, lambda _, v: setattr(widget, 'label', v))
        with widget:
            for child in gui.children:
                self.create_component(child)
        return widget

    def __enter__(self):
        self._server = viser.ViserServer()
        print("http://localhost:8080")
        self.create_component(self._spec)
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        del exc_type, exc_value, traceback
        self.close()

    def close(self):
        if self._server is not None:
            print("Stopping Viser server...")
            self._server.stop()
            self._server = None

# Validate all components are handled
ViserGui._validate_all_components_handled()
