# TODO: safe thread and process handling
import threading
import dill
import multiprocessing
import sys
from PyQt5.QtWidgets import QApplication, QWidget, QLabel, QPushButton, QLineEdit, QHBoxLayout, QComboBox, QSlider, QCheckBox
from PyQt5.QtWidgets import QFormLayout, QSizePolicy, QGroupBox
from PyQt5 import QtCore
from PyQt5.QtCore import Qt
from . import _components as components
from ._viewmodel import bind, ViewModel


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


def create_button(gui, model, create_component):
    del create_component  # Unused in this function
    widget = QPushButton(_bind_evaluate(model, gui.label))
    widget.setEnabled(not _bind_evaluate(model, gui.disabled))
    _bind_onchange(model, gui.label, lambda _, v: widget.setText(v))
    _bind_onchange(model, gui.disabled, lambda _, v: widget.setEnabled(not v))
    if gui.onclick:
        def handle_clicked():
            callback = _bind_evaluate(model, gui.onclick)
            print(callback)
            if callback:
                callback()
        widget.clicked.connect(handle_clicked)
    return widget


def create_textbox(gui, model, create_component):
    del create_component  # Unused in this function
    widget = QLineEdit(_bind_evaluate(model, gui.text))
    _bind_onchange(model, gui.text, lambda _, v: widget.setText(v))
    widget.setEnabled(not _bind_evaluate(model, gui.disabled))
    _bind_onchange(model, gui.disabled, lambda _, v: widget.setEnabled(not v))
    # Bind back the value
    if isinstance(gui.text, bind) and gui.text.twoway:
        widget.textChanged.connect(lambda text: gui.text(model, text))
    return widget


def create_label(gui, model, create_component):
    del create_component  # Unused in this function
    widget = QLabel(_bind_evaluate(model, gui.text))
    widget.setVisible(bool(_bind_evaluate(model, gui.visible)))
    _bind_onchange(model, gui.visible, lambda _, v: widget.setVisible(v))
    _bind_onchange(model, gui.text, lambda _, v: widget.setText(v))
    return widget


def create_checkbox(gui, model, create_component):
    del create_component  # Unused in this function
    widget = QCheckBox()
    widget.setText(_bind_evaluate(model, gui.label))
    widget.setChecked(_bind_evaluate(model, gui.checked))
    widget.setEnabled(not _bind_evaluate(model, gui.disabled))
    _bind_onchange(model, gui.label, lambda _, v: widget.setText(v))
    _bind_onchange(model, gui.checked, lambda _, v: widget.setChecked(v))
    _bind_onchange(model, gui.disabled, lambda _, v: widget.setEnabled(not v))
    if isinstance(gui.checked, bind) and gui.checked.twoway:
        # Bind back the value
        widget.toggled.connect(lambda checked: gui.checked(model, checked))
    return widget


def create_slider(gui, model, create_component):
    del create_component  # Unused in this function
    widget = QSlider(Qt.Horizontal)
    widget.setMinimum(_bind_evaluate(model, gui.min))
    widget.setMaximum(_bind_evaluate(model, gui.max))
    widget.setValue(_bind_evaluate(model, gui.value))
    widget.setEnabled(not _bind_evaluate(model, gui.disabled))
    _bind_onchange(model, gui.min, lambda _, v: widget.setMinimum(v))
    _bind_onchange(model, gui.max, lambda _, v: widget.setMaximum(v))
    _bind_onchange(model, gui.value, lambda _, v: widget.setValue(v))
    _bind_onchange(model, gui.disabled, lambda _, v: widget.setEnabled(not v))
    if isinstance(gui.value, bind) and gui.value.twoway:
        # Bind back the value
        widget.valueChanged.connect(lambda value: gui.value(model, value))
    return widget


def create_dropdown(gui, model, create_component):
    del create_component  # Unused in this function
    widget = QComboBox()
    widget.setEnabled(not _bind_evaluate(model, gui.disabled))
    _bind_onchange(model, gui.disabled, lambda _, v: widget.setEnabled(not v))
    options = _bind_evaluate(model, gui.options)
    widget.addItems(options)
    if gui.value:
        value = _bind_evaluate(model, gui.value)
        if value in options:
            widget.setCurrentText(value)
        _bind_onchange(model, gui.value, lambda _, v: widget.setCurrentText(v))
        if isinstance(gui.value, bind) and gui.value.twoway:
            # Bind back the value
            widget.currentTextChanged.connect(lambda text: gui.value(model, text))
    return widget


def create_field(gui, model, create_component):
    widget = QWidget()
    layout = QHBoxLayout(widget)
    # Remove the default spacing
    layout.setContentsMargins(0, 0, 0, 0)
    label_widget = create_component(components.Label(text=gui.label), model)
    input_widget = create_component(gui.input, model)
    layout.addWidget(label_widget)
    layout.addWidget(input_widget)
    widget.setLayout(layout)
    label_widget.setFixedWidth(90)
    # Let the other widget expand
    input_widget.setSizePolicy(input_widget.sizePolicy().horizontalPolicy(), 
                               input_widget.sizePolicy().verticalPolicy())

    return widget


def _create_panel_layout(gui, model, widget, create_component):
    layout = QFormLayout(widget)
    layout.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
    widget.setLayout(layout)
    for child in gui.children:
        if isinstance(child, components.Field):
            # For fields, we create a custom layout
            label_widget = create_component(components.Label(text=child.label), model)
            input_widget = create_component(child.input, model)
            input_widget.setSizePolicy(QSizePolicy.Expanding,
                                       input_widget.sizePolicy().verticalPolicy())
            input_widget.setToolTip(_bind_evaluate(model, child.hint))
            _bind_onchange(model, child.hint, lambda _, v: input_widget.setToolTip(v))
            layout.addRow(label_widget, input_widget)
        else:
            child_widget = create_component(child, model)
            layout.addRow(child_widget)
    return widget


def create_panel(gui, model, create_component):
    widget = QWidget()
    return _create_panel_layout(gui, model, widget, create_component)


def create_group(gui, model, create_component):
    widget = QGroupBox(_bind_evaluate(model, gui.label))
    _bind_onchange(model, gui.label, lambda _, v: widget.setTitle(v))
    return _create_panel_layout(gui, model, widget, create_component)


class PyQtGuiMain:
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

    def __init__(self, spec, model):
        self._spec = spec
        self._model = model

    @classmethod
    def create_component(cls, gui, model):
        handler = cls._component_handlers.get(type(gui))
        if handler:
            return handler(gui, model, cls.create_component)
        else:
            raise TypeError(f"Unsupported GUI type {type(gui)}")

    def run(self):
        app = QApplication(sys.argv)
        spec, model = self._spec, self._model
        widget = self.create_component(spec, model)
        widget.setWindowTitle("PyQt – Hello App")
        widget.resize(300, 150)
        widget.show()
        app.exec()


class CallbackProxy:
    registry = {}

    def __eq__(self, other):
        if isinstance(other, CallbackProxy):
            return self.callback_id == other.callback_id
        return False

    def __hash__(self):
        return hash(self.callback_id)

    def __init__(self, callback, queue=None):
        self.queue = queue
        self.callback_id = id(callback)
        self.registry[self.callback_id] = callback

    def __call__(self, *args, **kwargs):
        self.queue.put((self.callback_id, args, kwargs))


def make_view_model_proxy(model):
    proxy = ViewModel()

    # We build a proxy from the model template
    changes = model.flatten()
    for key, value in changes.items():
        if callable(value):
            # We assume a callback here
            callback = CallbackProxy(value)
            changes[key] = callback
    proxy.update(changes)
    return proxy


class MessagingThread(QtCore.QThread):
    message_received = QtCore.pyqtSignal(object)

    def __init__(self, in_queue):
        super().__init__()
        self.in_queue = in_queue

    def run(self):
        while True:
            try:
                message = self.in_queue.get(timeout=1)
                if message is None:
                    break
                self.message_received.emit(message)
            except multiprocessing.queues.Empty:
                continue


class PyQtGui(PyQtGuiMain):
    def __init__(self, spec, model: ViewModel):
        super().__init__(spec, model)
        self._process = None
        self._thread = None
        self._in_queue = None
        self._out_queue = None
        self._on_model_change_local_disabled = False
        model.onchange(self._on_model_change_local)

    def _on_model_change_local(self, changes):
        # Handle model changes if needed
        if self._in_queue is not None and not self._on_model_change_local_disabled:
            changes = changes.copy()
            for k, v in changes.items():
                if callable(v):
                    # We assume this is a callback
                    changes[k] = CallbackProxy(v)
            self._in_queue.put(changes)

    def _update_model_local(self, changes):
        try:
            # We need to prevent the model from sending back changes
            self._on_model_change_local_disabled = True
            self._model.update(changes)
        finally:
            self._on_model_change_local_disabled = False

    @classmethod
    def _update_model_remote(cls, model, out_queue, changes):
        # Update the model with the received message
        deleted_callbacks = set()
        added_callbacks = set()
        for v in changes.values():
            if isinstance(v, CallbackProxy):
                # If the value is a callback, we need to add it to the registry
                v.queue = out_queue
                added_callbacks.add(v.callback_id)
        old_state = model.update(changes)
        for v in old_state.values():
            if isinstance(v, CallbackProxy):
                # If the old value was a callback, we need to remove it from the registry
                if v.callback_id not in added_callbacks:
                    deleted_callbacks.add(v.callback_id)
        if deleted_callbacks:
            # If some of the callbacks were deleted, we need to remove them from the registry
            out_queue.put((None, (None, deleted_callbacks), {}))

    @classmethod
    def _on_model_change_remote(cls, out_queue, changes):
        out_queue.put((None, (changes, None), {}))

    @classmethod
    def _run_app(cls, args, in_queue, out_queue):
        def on_model_change(*args):
            if on_model_change_disabled:
                return
            cls._on_model_change_remote(out_queue, *args)

        # We need to disable the update callback on model changes
        def update_model_remote(*args):
            nonlocal on_model_change_disabled
            try:
                on_model_change_disabled = True
                cls._update_model_remote(model, out_queue, *args)
            finally:
                on_model_change_disabled = False

        on_model_change_disabled = False
        spec, model = dill.loads(args)
        model.onchange(on_model_change)
        app = QApplication(sys.argv)
        update_model_thread = MessagingThread(in_queue)
        update_model_thread.message_received.connect(update_model_remote)
        widget = cls.create_component(spec, model)
        widget.setWindowTitle("PyQt – Hello App")
        widget.resize(300, 150)
        widget.show()
        update_model_thread.start()
        app.exec()

    def _run_callback_thread_local(self):
        while True:
            try:
                message = self._out_queue.get(timeout=1)
                if message is None:
                    break
                callback_id, args, kwargs = message
                if callback_id is None:
                    # This is a special message to delete callbacks
                    changes, deleted_callbacks = args
                    if deleted_callbacks:
                        for callback_id in deleted_callbacks:
                            CallbackProxy.registry.pop(callback_id, None)
                    if changes:
                        # Update model with the changes
                        self._update_model_local(changes)
                callback_proxy = CallbackProxy.registry.get(callback_id)
                if callback_proxy:
                    callback_proxy(*args, **kwargs)
            except multiprocessing.queues.Empty:
                continue

    def __enter__(self):
        if self._thread is not None:
            raise RuntimeError("GUI is already initialized.")
        self._in_queue = multiprocessing.Queue()
        self._out_queue = multiprocessing.Queue()
        view_model_proxy = make_view_model_proxy(self._model)
        args = (self._spec, view_model_proxy)
        args = dill.dumps(args)
        self._process = multiprocessing.Process(target=self._run_app, args=(args, self._in_queue, self._out_queue))
        self._callback_thread = threading.Thread(target=self._run_callback_thread_local, daemon=True)
        self._callback_thread.start()
        self._process.start()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        del exc_type, exc_value, traceback
        self.close()

    def close(self):
        if self._in_queue is not None:
            self._in_queue.put(None)
        if self._out_queue is not None:
            self._out_queue.put(None)
        self._process.join(timeout=1)
        if self._process.is_alive():
            self._process.terminate()
        self._process = None
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait()
        self._in_queue = None
        self._out_queue = None


# Validate all components are handled
PyQtGuiMain._validate_all_components_handled()
PyQtGui._validate_all_components_handled()
