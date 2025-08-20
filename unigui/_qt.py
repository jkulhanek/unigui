# TODO: safe thread and process handling
import threading
import dill
import multiprocessing
import sys
from PyQt5 import QtWidgets
from PyQt5.QtWidgets import QApplication, QWidget, QLabel, QPushButton, QLineEdit, QHBoxLayout, QComboBox, QSlider, QCheckBox
from PyQt5.QtWidgets import QFormLayout, QSizePolicy, QGroupBox
from PyQt5 import QtCore, QtGui
from PyQt5.QtGui import QPixmap, QImage
from PyQt5.QtCore import Qt
from . import _components as components
from ._viewmodel import bind, ViewModel
from ._utils import make_async_throttled_dispatcher


def _bind_evaluate(model, binding):
    if isinstance(binding, bind):
        return binding(model)
    return binding


def _matplotlib_render_figure_wrapper(callback):
    canvas_cache = {}
    figure = None

    def fn(input, *args, **kwargs):
        nonlocal figure
        id, bbox, device_pixel_ratio, size_inches = input
        left, top, bottom, right = bbox
        import matplotlib
        from matplotlib.transforms import Bbox
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        canvas = canvas_cache.get(id)
        if canvas is None:
            canvas = FigureCanvasAgg()
            canvas._set_device_pixel_ratio(device_pixel_ratio)
            dpi = canvas.figure.dpi
            canvas_cache[id] = canvas

        # Draw the figure using the callback
        with matplotlib.rc_context():
            if figure is not None: figure.clear()
            figure = callback(figure, *args, **kwargs)
            figure.set_canvas(canvas)
            canvas.figure = figure
            # Set correct canvas size
            canvas.figure.set_size_inches(*size_inches, forward=False)
            canvas.figure.set_dpi(dpi)
            canvas.draw()
            # create a buffer using the image bounding box
            bbox = Bbox([[left, bottom], [right, top]])
            mv = memoryview(canvas.copy_from_bbox(bbox))
            return (mv.tobytes(), mv.format, mv.shape)
    return fn


_wrappers = {
    "matplotlib_render_figure": _matplotlib_render_figure_wrapper,
}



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


def _bind_value_and_onchange(model, binding, callback):
    old_value = binding
    if isinstance(binding, bind):
        old_value = binding(model)
        def _callback(*args):
            del args
            nonlocal old_value
            new_value = binding(model)
            if new_value != old_value:
                callback(new_value)
                old_value = new_value
        model.onchange(_callback)
    callback(old_value)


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


class QColorEdit(QtWidgets.QLineEdit):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self._color = None
        self.textChanged.connect(self._on_text_changed)

        # Make readonly and reserve space on the left for the color dot
        self.setReadOnly(True)
        self.setTextMargins(24, 0, 0, 0)  # left, top, right, bottom

        # Ensure initial paint reflects current text (if any)
        self._on_text_changed(self.text())

    def _on_text_changed(self, text):
        c = QtGui.QColor(text)
        self._color = c if c.isValid() else None
        self.update()  # repaint to refresh the dot

    def paintEvent(self, event):
        # Let QLineEdit paint itself first
        super().paintEvent(event)

        # Then overlay the color dot on the left
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)

        radius = 6
        x = 8
        cy = self.height() // 2
        rect_x = x
        rect_y = cy - radius
        rect_w = rect_h = radius * 2

        if self._color is not None:
            # Filled circle + subtle outline
            painter.setPen(Qt.NoPen)
            painter.setBrush(QtGui.QBrush(self._color))
            painter.drawEllipse(rect_x, rect_y, rect_w, rect_h)

            pen = QtGui.QPen(self.palette().color(QtGui.QPalette.Dark))
            pen.setWidth(1)
            painter.setPen(pen)
            painter.setBrush(QtCore.Qt.NoBrush if hasattr(QtCore, "Qt") else Qt.NoBrush)
            painter.drawEllipse(rect_x, rect_y, rect_w, rect_h)
        else:
            # Invalid color → just a neutral ring
            pen = QtGui.QPen(self.palette().color(QtGui.QPalette.Mid))
            pen.setWidth(1)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(rect_x, rect_y, rect_w, rect_h)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            start = self._color or QtGui.QColor(self.text())
            color = QtWidgets.QColorDialog.getColor(start, self, "Select Color")
            if color.isValid():
                self.setText(color.name())  # triggers _on_text_changed → repaint
                return
        super().mousePressEvent(event)


def create_colorpicker(gui, model, create_component):
    del create_component  # Unused in this function
    widget = QColorEdit(_bind_evaluate(model, gui.value))
    _bind_onchange(model, gui.value, lambda _, v: widget.setText(v))
    widget.setEnabled(not _bind_evaluate(model, gui.disabled))
    _bind_onchange(model, gui.disabled, lambda _, v: widget.setEnabled(not v))
    # Bind back the value
    if isinstance(gui.value, bind) and gui.value.twoway:
        widget.textChanged.connect(lambda text: gui.value(model, text))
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
    _bind_value_and_onchange(model, gui.visible, lambda v: widget.setVisible(v))
    widget.hide()
    return widget


def _create_panel_layout(gui, model, widget, create_component):
    layout = QFormLayout(widget)
    layout.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
    widget.setLayout(layout)
    for child in gui.children:
        print(child)
        if isinstance(child, components.Field):
            # For fields, we create a custom layout
            label_widget = create_component(components.Label(text=child.label), model)
            input_widget = create_component(child.input, model)
            input_widget.setSizePolicy(QSizePolicy.Expanding,
                                       input_widget.sizePolicy().verticalPolicy())
            _bind_value_and_onchange(model, child.hint, lambda v: input_widget.setToolTip(v))
            _bind_value_and_onchange(model, child.visible, 
                                     lambda v, w1=label_widget, w2=input_widget: (w1.setVisible(v), w2.setVisible(v)))
            layout.addRow(label_widget, input_widget)
        else:
            child_widget = create_component(child, model)
            layout.addRow(child_widget)
    return widget


def create_vertical_stack(gui, model, create_component):
    widget = QWidget()
    widget = _create_panel_layout(gui, model, widget, create_component)
    layout = widget.layout()
    # Remove the default spacing
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    return widget


def create_control_panel(gui, model, create_component):
    widget = QWidget()
    widget = _create_panel_layout(gui, model, widget, create_component)
    widget.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
    return widget


def create_group(gui, model, create_component):
    widget = QGroupBox(_bind_evaluate(model, gui.label))
    _bind_onchange(model, gui.label, lambda _, v: widget.setTitle(v))
    return _create_panel_layout(gui, model, widget, create_component)


def create_horizontal_stack(gui: components.HorizontalStack, model, create_component):
    widget = QWidget()
    layout = QHBoxLayout(widget)
    # Remove the default spacing
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)

    sizes = gui.sizes
    if not sizes:
        # Create default sizes
        sizes = [('45ch') if isinstance(x, (components.ControlPanel, components.Tabs)) else ('1fr') for x in gui.children]

    for child, size in zip(gui.children, sizes):
        child_widget = create_component(child, model)
        # Apply sizes
        layout.addWidget(child_widget)
        if size.endswith('fr'):
            size_number = int(size[:-2])
            child_widget.setMinimumWidth(0)  # Allow it to shrink
            child_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            layout.setStretchFactor(child_widget, size_number)
        elif size.endswith('px'):
            size_number = int(size[:-2])
            child_widget.setMinimumWidth(size_number)
            child_widget.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
            layout.setStretchFactor(child_widget, 0)
    return widget


def create_matplotlib_figure(gui: components.MatplotlibFigure, model, create_component):
    del create_component
    from matplotlib.backends.backend_qtagg import FigureCanvas
    from matplotlib.figure import Figure

    fig = Figure()
    class Canvas(FigureCanvas):
        def paintEvent(self, event):
            self._draw_idle()
            if not hasattr(self, 'renderer'): return
            painter = QtGui.QPainter(self)
            try:
                rect = event.rect()
                width = rect.width() * self.device_pixel_ratio
                height = rect.height() * self.device_pixel_ratio
                left, top = self.mouseEventCoords(rect.topLeft())
                bottom = top - height
                right = left + width

                bbox = (left, top, bottom, right)
                painter.eraseRect(rect)  # clear the widget canvas

                callback = _bind_evaluate(model, gui.render)
                if callback is not None:
                    w = self.size().width() * self.device_pixel_ratio
                    h = self.size().height() * self.device_pixel_ratio
                    dpival = self.figure.dpi
                    winch = w / dpival
                    hinch = h / dpival
                    size_inches = (winch, hinch)
                    result = callback.dispatch(((id(self), bbox, self.device_pixel_ratio, size_inches),), {}, wrapper="matplotlib_render_figure")
                    if result is not None:
                        data, format, shape = result
                        mv = memoryview(data).cast(format=format, shape=shape)
                        qimage = QtGui.QImage(mv, shape[1], shape[0], QtGui.QImage.Format.Format_RGBA8888)
                        qimage.setDevicePixelRatio(self.device_pixel_ratio)
                        # set origin using original QT coordinates
                        origin = QtCore.QPoint(rect.left(), rect.top())
                        painter.drawImage(origin, qimage)
                self._draw_rect_callback(painter)
            finally:
                painter.end()

    _bind_value_and_onchange(model, gui.render, lambda v: fig.canvas.draw_idle() if v else None)
    return Canvas(fig)


def create_image(gui: components.Image, model, create_component):
    def _get_pixmap(bitmap: components.Bitmap):
        w, h = bitmap.get_size()
        mv = bitmap.get_bitmap_rgba_uint8()
        img = QImage(mv, w, h, w*4, QImage.Format_RGBA8888)
        img._keepalive = (mv, bitmap)
        return QPixmap.fromImage(img)

    class QViewport(QLabel):
        def resizeEvent(self, event):
            size = self.size()
            if isinstance(gui.size, bind) and gui.size.twoway:
                gui.size(model, (size.width(), size.height()))
            super().resizeEvent(event)

        def sizeHint(self): return QtCore.QSize(0, 0)
        def minimumSizeHint(self): return QtCore.QSize(0, 0)

    widget = QViewport()
    pixmap = QPixmap()
    bitmap = _bind_evaluate(model, gui.bitmap)
    pixmap = _get_pixmap(bitmap)
    widget.setPixmap(pixmap)
    widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
    widget.setAlignment(Qt.AlignCenter)
    def update_bitmap(model, new_bitmap):
        del model
        nonlocal pixmap
        new_pixmap = _get_pixmap(new_bitmap)
        pixmap.swap(new_pixmap)
        widget.setPixmap(pixmap)
        widget.adjustSize()
    _bind_onchange(model, gui.bitmap, update_bitmap)
    return widget


def create_sidebar_layout(gui, model, create_component):
    window = QtWidgets.QMainWindow()
    widget = QWidget()
    layout = QHBoxLayout(widget)
    widget.setLayout(layout)

    # Remove the default spacing
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)

    sidebar_widget = create_component(gui.sidebar, model)
    main_widget = create_component(gui.main, model)

    # Add the sidebar and main widgets to the layout
    layout.addWidget(main_widget)
    layout.addWidget(sidebar_widget)

    # Set stretch factors to give sidebar a fixed size and main a flexible size
    layout.setStretchFactor(main_widget, 1)
    layout.setStretchFactor(sidebar_widget, 0)

    # Set starting size of main widget to be roughly 70% of the total width
    sidebar_widget.setMinimumWidth(200)  # Fixed width for sidebar
    main_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    if gui.menu:
        # Create a menu bar if specified
        menubar = QtWidgets.QMenuBar(window)
        for item in gui.menu:
            menu = menubar.addMenu(item.label)
            _bind_onchange(model, item.label, lambda _, v, m=menu: m.setTitle(v))
            def menu_triggered(action_bind):
                callback = _bind_evaluate(model, action_bind)
                if callable(callback):
                    callback()
            menu.triggered.connect(lambda _, action_bind=item.action: menu_triggered(action_bind))
            if item.disabled:
                menu.setEnabled(_bind_evaluate(model, item.disabled))
            _bind_onchange(model, item.disabled, lambda _, v: menu.setEnabled(not v))

        menubar.setNativeMenuBar(False)
        window.setMenuBar(menubar)

    window.setWindowTitle(_bind_evaluate(model, gui.title) or "")
    _bind_onchange(model, gui.title, lambda _, v: window.setWindowTitle(v or ""))
    window.resize(800, 600)
    window.setCentralWidget(widget)
    return window


def create_tabs(gui, model, create_component):
    widget = QWidget()
    layout = QHBoxLayout(widget)
    widget.setLayout(layout)

    tab_widget = QtWidgets.QTabWidget()
    for child in gui.children:
        assert isinstance(child, components.Tab), "Tabs can only contain Tab components"
        child_widget = create_component(components.ControlPanel(children=child.children), model)
        child_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        tab_widget.addTab(child_widget, _bind_evaluate(model, child.label))
        _bind_onchange(model, child.label, lambda _, v, w=tab_widget: w.setTabText(w.indexOf(child_widget), v))

    tab_widget.setCurrentIndex(_bind_evaluate(model, gui.selected))
    _bind_onchange(model, gui.selected, lambda _, v: tab_widget.setCurrentIndex(v))
    if isinstance(gui.selected, bind) and gui.selected.twoway:
        tab_widget.currentChanged.connect(lambda index: gui.selected(model, index))
    layout.addWidget(tab_widget)
    return widget


class PyQtGuiMain:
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
        components.HorizontalStack: create_horizontal_stack,
        components.VerticalStack: create_vertical_stack,
        components.Image: create_image,
        components.SidebarLayout: create_sidebar_layout,
        components.MatplotlibFigure: create_matplotlib_figure,
        components.Tabs: create_tabs,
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

    def dispatch(self, args, kwargs, *, wrapper=None):
        recv_end, send_end = multiprocessing.Pipe(duplex=False)
        try:
            self.queue.put(("call", self.callback_id, args, kwargs, send_end, wrapper))
            result, error = recv_end.recv()
            if error:
                raise RuntimeError(error)
        finally:
            send_end.close()
            recv_end.close()
        return result

    def __call__(self, *args, **kwargs):
        self.dispatch(args, kwargs)


def _replace_calls_with_proxies(changes):
    # We build a proxy from the model template
    changes = changes.copy()
    for key, value in changes.items():
        if callable(value):
            # We assume a callback here
            callback = CallbackProxy(value)
            changes[key] = callback
    return changes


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
        model.onchange(self._on_model_change_local)
        self._disable_changes = None

    def _on_model_change_local(self, changes):
        # Handle model changes if needed
        if self._in_queue is not None and changes != self._disable_changes:
            changes = changes.copy()
            for k, v in changes.items():
                if callable(v):
                    # We assume this is a callback
                    changes[k] = CallbackProxy(v)
            self._in_queue.put(changes)

    def _update_model_local(self, changes):
        # We need to prevent the model from sending back changes
        try:
            self._disable_changes = changes.copy()
            self._model.update(changes)
        finally:
            self._disable_changes = None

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
            out_queue.put(("delete", None, (None, deleted_callbacks), {}))

    @classmethod
    def _on_model_change_remote(cls, out_queue, changes):
        out_queue.put(("delete", None, (changes, None), {}))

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
        spec, initial_state = dill.loads(args)
        model = ViewModel()
        for v in initial_state.values():
            if isinstance(v, CallbackProxy):
                # If the value is a callback, we need to create a proxy
                v.queue = out_queue
        model.update(initial_state)
        model.onchange(on_model_change)
        app = QApplication(sys.argv)
        update_model_thread = MessagingThread(in_queue)
        update_model_thread.message_received.connect(update_model_remote)
        widget = cls.create_component(spec, model)
        widget.show()
        widget.resize(800, 600)
        update_model_thread.start()
        app.exec()

    def _run_callback_thread_local(self):
        async_dispatcher = make_async_throttled_dispatcher()
        current_changes = {}
        while True:
            try:
                message = self._out_queue.get(timeout=1)
                if message is None:
                    break
                call_type, *rest = message
                if call_type == "delete":
                    # This is a special message to delete callbacks
                    _, args, kwargs = rest
                    changes, deleted_callbacks = args
                    if deleted_callbacks:
                        for callback_id in deleted_callbacks:
                            CallbackProxy.registry.pop(callback_id, None)
                    if changes:
                        # Update model with the changes
                        current_changes.update(changes)
                        def _update():
                            nonlocal current_changes
                            if not current_changes: return
                            current_changes, _changes = {}, current_changes
                            self._update_model_local(_changes)
                        async_dispatcher(_update)
                elif call_type == "call":
                    id, args, kwargs, send_end, wrapper = rest
                    proxy = CallbackProxy.registry.get(id)
                    try:
                        if not proxy:
                            raise ValueError(f"Callback with ID {id} not found.")
                        if wrapper is not None:
                            wrapper = _wrappers[wrapper]
                            proxy = wrapper(proxy)
                        result = proxy(*args, **kwargs)
                        send_end.send((result, None))
                    except Exception as e:
                        send_end.send((None, Exception(f"Error in callback {id}: {e}")))
                    finally:
                        send_end.close()
                else:
                    raise ValueError(f"Unknown message type: {call_type}")
            except multiprocessing.queues.Empty:
                continue

    def __enter__(self):
        if self._thread is not None:
            raise RuntimeError("GUI is already initialized.")
        self._in_queue = multiprocessing.Queue()
        self._out_queue = multiprocessing.Queue()
        args = (self._spec, _replace_calls_with_proxies(self._model.flatten()))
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
