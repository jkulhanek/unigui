# Fix 3D
from PyQt5.QtGui import QSurfaceFormat
fmt = QSurfaceFormat()
# fmt.setVersion(2, 1)
fmt.setVersion(3, 3)
# fmt.setProfile(QSurfaceFormat.CompatibilityProfile)
fmt.setProfile(QSurfaceFormat.CompatibilityProfile)
QSurfaceFormat.setDefaultFormat(fmt)


from types import SimpleNamespace
import numpy as np
import sys
from functools import partial
import weakref
import dataclasses
import threading
import dill
import multiprocessing
import sys
from PyQt5 import QtWidgets
from PyQt5.QtWidgets import QApplication, QWidget, QLabel, QPushButton, QLineEdit, QHBoxLayout, QComboBox, QSlider, QCheckBox
from PyQt5.QtWidgets import QFormLayout, QSizePolicy, QGroupBox
from PyQt5 import QtCore, QtGui, QtWidgets, QtOpenGL
from PyQt5.QtGui import QPixmap, QImage
from PyQt5.QtCore import Qt
from . import _components as components
from ._viewmodel import bind, ViewModel, ViewModelProxy, computed_property, get_dependencies, IgnoreUpdate, pure
from ._utils import make_async_throttled_dispatcher



def _bind_evaluate(model, binding):
    if isinstance(binding, bind):
        return binding(model)
    return binding


def _matplotlib_render_figure_wrapper(callback):
    def fn(input, *args, **kwargs):
        global worker
        id, bbox, size_inches, dpi, rebuild = input
        left, top, bottom, right = bbox
        import matplotlib
        from matplotlib.transforms import Bbox
        import matplotlib.backends.backend_agg as backend_agg
        figure = _matplotlib_render_figure_wrapper.figure_cache.get(id)
        canvas = figure.canvas if figure is not None else None
        # Draw the figure using the callback
        with matplotlib.rc_context():
            if figure is None or rebuild:
                if figure is not None: figure.clear()
                figure = callback(figure, *args, **kwargs)
            _matplotlib_render_figure_wrapper.figure_cache[id] = figure

        if canvas is None:
            canvas = backend_agg.FigureCanvasAgg(figure)

        figure.set_canvas(canvas)
        canvas.figure = figure

        # Set correct canvas size
        canvas.figure.set_dpi(dpi)
        canvas.figure.set_size_inches(*size_inches, forward=True)
        canvas.draw()
        # create a buffer using the image bounding box
        bbox = Bbox([[left, bottom], [right, top]])
        mv = memoryview(canvas.copy_from_bbox(bbox))
        out = (mv.tobytes(), mv.format, mv.shape)
        return out
    return fn


_matplotlib_render_figure_wrapper.figure_cache = {}
_wrappers = {
    "matplotlib_render_figure": _matplotlib_render_figure_wrapper,
}


class QtCustomComponent:
    def __init__(self, gui, model, create_component, *args, **kwargs):
        self._model = model
        self._gui = gui
        self._create_component = create_component
        self._attached_callbacks = attached_callbacks = []
        super().__init__(*args, **kwargs)
        def _delete_attached_callbacks(_=None):
            # Unbind all bindings
            while attached_callbacks:
                model.remove_onchange(attached_callbacks.pop())
        self.destroyed.connect(_delete_attached_callbacks)

    def _connect_onchange(self, signal, binding):
        if isinstance(binding, bind) and binding.twoway:
            def _callback(value):
                binding(self._model, value)
            signal.connect(_callback)

    def _bind_value(self, binding, obj, callback, callback_immediately=True):
        out = None
        old_value = binding
        weakself = weakref.ref(obj)
        if isinstance(binding, bind):
            old_value = binding(self._model)
            def _callback(model, *args):
                self = weakself()
                if self is None:
                    return
                del args
                nonlocal old_value
                new_value = binding(model)
                if new_value != old_value:
                    callback(self, new_value)
                    old_value = new_value
            out = self._model.onchange(_callback)
            self._attached_callbacks.append(out)
        if callback_immediately:
            callback(obj, old_value)
        return out


class Button(QtCustomComponent, QtWidgets.QPushButton):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bind_value(self._gui.label, self, lambda self, v: self.setText(v))
        self._bind_value(self._gui.disabled, self, lambda self, v: self.setEnabled(not v))
        if self._gui.onclick:
            def handle_clicked():
                callback = _bind_evaluate(self._model, self._gui.onclick)
                if callback:
                    callback()
            self.clicked.connect(handle_clicked)


class TextBox(QtCustomComponent, QtWidgets.QLineEdit):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bind_value(self._gui.text, self, lambda self, v: self.setText(str(v)))
        self._bind_value(self._gui.disabled, self, lambda self, v: self.setEnabled(not v))
        # Bind back the value
        self._connect_onchange(self.textChanged, self._gui.text)


class ColorPicker(QtCustomComponent, QtWidgets.QLineEdit):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bind_value(self._gui.value, self, lambda self, v: self.setText(v))
        self._bind_value(self._gui.disabled, self, lambda self, v: self.setEnabled(not v))
        self._color = None
        self.textChanged.connect(self._on_text_changed)
        self._connect_onchange(self.textChanged, self._gui.value)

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



class Label(QtCustomComponent, QtWidgets.QLabel):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bind_value(self._gui.visible, self, lambda self, v: self.setVisible(bool(v)))
        self._bind_value(self._gui.text, self, lambda self, v: self.setText(str(v)))


class CheckBox(QtCustomComponent, QtWidgets.QCheckBox):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bind_value(self._gui.label, self, lambda self, v: self.setText(str(v)))
        self._bind_value(self._gui.checked, self, lambda self, v: self.setChecked(bool(v)))
        self._bind_value(self._gui.disabled, self, lambda self, v: self.setEnabled(not v))
        self._connect_onchange(self.toggled, self._gui.checked)


class Slider(QtCustomComponent, QtWidgets.QSlider):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, Qt.Horizontal, **kwargs)
        self._bind_value(self._gui.min, self, lambda self, v: self.setMinimum(int(v)))
        self._bind_value(self._gui.max, self, lambda self, v: self.setMaximum(int(v)))
        self._bind_value(self._gui.value, self, lambda self, v: self.setValue(int(v)))
        self._bind_value(self._gui.disabled, self, lambda self, v: self.setEnabled(not v))
        self._connect_onchange(self.valueChanged, self._gui.value)


class Dropdown(QtCustomComponent, QtWidgets.QComboBox):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bind_value(self._gui.disabled, self, lambda self, v: self.setEnabled(not v))
        # TODO: observable items
        options = _bind_evaluate(self._model, self._gui.options)
        self.addItems(options)
        if self._gui.value:
            value = _bind_evaluate(self._model, self._gui.value)
            if value in options:
                self.setCurrentText(value)
            self._bind_value(self._gui.value, self, lambda self, v: self.setCurrentText(v), callback_immediately=False)
            self._connect_onchange(self.currentTextChanged, self._gui.value)


class Field(QtCustomComponent, QWidget):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bind_value(self._gui.visible, self, lambda self, v: self.setVisible(bool(v)))
            # Layout will be created in create_field
        layout = QHBoxLayout(self)
        # Remove the default spacing
        layout.setContentsMargins(0, 0, 0, 0)
        label_widget = self._create_component(components.Label(text=self._gui.label), self._model)
        input_widget = self._create_component(self._gui.input, self._model)
        layout.addWidget(label_widget)
        layout.addWidget(input_widget)
        self.setLayout(layout)
        label_widget.setFixedWidth(90)
        # Let the other widget expand
        input_widget.setSizePolicy(input_widget.sizePolicy().horizontalPolicy(), 
                                   input_widget.sizePolicy().verticalPolicy())
        self._bind_value(self._gui.visible, self, lambda self, v: self.setVisible(v))
        self.hide()


def _create_panel_layout(gui, model, widget, create_component, bind_value):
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
            bind_value(child.hint, input_widget, lambda w, v: w.setToolTip(v))
            bind_value(child.visible, input_widget, lambda w, v: w.setVisible(v))
            bind_value(child.visible, label_widget, lambda w, v: w.setVisible(v))
            layout.addRow(label_widget, input_widget)
        else:
            child_widget = create_component(child, model)
            layout.addRow(child_widget)


class VerticalStack(QtCustomComponent, QWidget):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _create_panel_layout(self._gui, self._model, self, self._create_component, self._bind_value)
        layout = self.layout()
        # Remove the default spacing
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)


class ControlPanel(QtCustomComponent, QWidget):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _create_panel_layout(self._gui, self._model, self, self._create_component, self._bind_value)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)


class Group(QtCustomComponent, QGroupBox):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bind_value(self._gui.label, self, lambda self, v: self.setTitle(v))
        _create_panel_layout(self._gui, self._model, self, self._create_component, self._bind_value)



class HorizontalStack(QtCustomComponent, QWidget):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        layout = QHBoxLayout(self)
        self.setLayout(layout)

        # Remove the default spacing
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        sizes = self._gui.sizes
        if not sizes:
            # Create default sizes
            sizes = [('45ch') if isinstance(x, (components.ControlPanel, components.Tabs)) else ('1fr') for x in self._gui.children]

        for child, size in zip(self._gui.children, sizes):
            child_widget = self._create_component(child, self._model)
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


class MatplotlibFigure(QtCustomComponent, QLabel):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._rebuild_figure = True

        def _onchange(self, v):
            if v:
                self._rebuild_figure = True
            # Repaint the widget
            self.update()
        self._bind_value(self._gui.render, self, _onchange)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        try:
            rect = event.rect()
            device_pixel_ratio = self.devicePixelRatioF() or 1.0
            width = rect.width() * device_pixel_ratio
            height = rect.height() * device_pixel_ratio

            left = rect.left() * device_pixel_ratio
            top = rect.top() * device_pixel_ratio + height
            bottom = top - height
            right = left + width
            bbox = (left, top, bottom, right)
            painter.eraseRect(rect)  # clear the widget canvas

            callback = _bind_evaluate(self._model, self._gui.render)
            if callback is not None:
                w = self.size().width() * device_pixel_ratio
                h = self.size().height() * device_pixel_ratio
                dpi = 100 * device_pixel_ratio
                winch = w / dpi
                hinch = h / dpi
                size_inches = (winch, hinch)

                result = callback.dispatch(((id(self), bbox, size_inches, dpi, self._rebuild_figure),), {}, wrapper="matplotlib_render_figure")

                self._rebuild_figure = False
                data, format, shape = result
                mv = memoryview(data).cast(format=format, shape=shape)
                qimage = QtGui.QImage(mv, shape[1], shape[0], QtGui.QImage.Format.Format_RGBA8888)
                qimage.setDevicePixelRatio(device_pixel_ratio)
                # set origin using original QT coordinates
                origin = QtCore.QPoint(rect.left(), rect.top())
                painter.drawImage(origin, qimage)
        finally:
            painter.end()



class Viewport3D(QtCustomComponent, QtOpenGL.QGLWidget):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._ctx = SimpleNamespace()
        self._ctx.size_changed = False
        self._ctx.initialized = False
        def _register_vbo(name, dtype, data):
            from OpenGL.arrays import vbo
            import numpy as np
            vbo_obj = vbo.VBO(np.array(data, dtype=dtype))
            setattr(self._ctx, name, vbo_obj)
            vbo_obj.bind()
            return vbo_obj
        def _register_array(name, dtype, data):
            import numpy as np
            array = np.array(data, dtype=dtype)
            setattr(self._ctx, name, array)
            return array
        self._ctx.register_vbo = _register_vbo
        self._ctx.register_array = _register_array
        weakself = weakref.ref(self)
        render_binding = self._gui.render
        def _model_onchange(model, changes):
            self = weakself()
            if not self: return
            if not render_binding.has_changed(model, changes): return
            self.repaint()
        if isinstance(self._gui.render, bind):
            self._attached_callbacks.append(self._model.onchange(_model_onchange))
        self._render_fn_cache = (None, None)

        myW = self
        print ("Widget context valid: " + str(myW.context().isValid()))
        print ("Widget format version: " + str(myW.format().majorVersion()))
        print ("Widget context format version: " + str(myW.context().format().majorVersion()))






    def initializeGL(self):
        import OpenGL.GL as gl        # python wrapping of OpenGL
        from OpenGL import GLU        # OpenGL Utility Library, extends OpenGL functionality

        self._ctx.gl = gl
        self._ctx.glu = GLU
        self.qglClearColor(QtGui.QColor(0, 0, 0))
        gl.glEnable(gl.GL_DEPTH_TEST)  # enable depth testing
         
    def resizeGL(self, width, height):
        self._ctx.size = (width, height)
        self._ctx.size_changed = True

    def paintGL(self):
        render_fn = _bind_evaluate(self._model, self._gui.render)
        if render_fn:
            if self._render_fn_cache[0] != render_fn.callback_id:
                pure_fn = _compile_pure_function(render_fn)
                self._render_fn_cache = (render_fn.callback_id, pure_fn)
            self._render_fn_cache[1](self._model, self._ctx)
        self._ctx.size_changed = False
        self._ctx.initialized = True


class Image(QtCustomComponent, QLabel):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setAlignment(Qt.AlignCenter)
        self._bind_value(self._gui.bitmap, self, Image._update_bitmap)

        self._resize_timer = QtCore.QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.timeout.connect(self._emit_size)
        self._pending_size = None
        # Reduce flicker by avoiding background clears between paints
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)

    def _update_bitmap(self, new_bitmap):
        # only update if content actually changed
        new_pixmap = self._get_pixmap(new_bitmap)
        old = self.pixmap()
        if old is None or old.cacheKey() != new_pixmap.cacheKey():
            # Avoid intermediate clears
            self.setUpdatesEnabled(False)
            self.setPixmap(new_pixmap)
            self.setUpdatesEnabled(True)
            self.update()

    def _get_pixmap(self, bitmap: components.Bitmap):
        w, h = bitmap.get_size()
        mv = bitmap.get_bitmap_rgba_uint8()
        img = QImage(mv, w, h, w * 4, QImage.Format_RGBA8888)
        # keep underlying buffer alive
        img._keepalive = (mv, bitmap)
        return QPixmap.fromImage(img)

    def resizeEvent(self, event):
        # Debounce resize notifications to avoid thrashing the model
        self._pending_size = (self.width(), self.height())
        # small delay groups rapid resizes (dragging window)
        self._resize_timer.start(16)  # ~60 FPS cadence
        super().resizeEvent(event)

    def _emit_size(self):
        if isinstance(self._gui.size, bind) and self._gui.size.twoway and self._pending_size:
            self._gui.size(self._model, self._pending_size)

    def sizeHint(self): return QtCore.QSize(0, 0)
    def minimumSizeHint(self): return QtCore.QSize(0, 0)


class Tabs(QtCustomComponent, QWidget):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.layout = QHBoxLayout(self)
        self.setLayout(self.layout)

        tab_widget = QtWidgets.QTabWidget()
        for i, child in enumerate(self._gui.children):
            assert isinstance(child, components.Tab), "Tabs can only contain Tab components"
            child_widget = self._create_component(components.ControlPanel(children=child.children), self._model)
            child_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            tab_widget.addTab(child_widget, _bind_evaluate(self._model, child.label))
            self._bind_value(child.label, tab_widget, lambda w, v, i=i: w.setTabText(i, v))

        self._bind_value(self._gui.selected, tab_widget, lambda w, v: w.setCurrentIndex(v))
        self._connect_onchange(tab_widget.currentChanged, self._gui.selected)
        self.layout.addWidget(tab_widget)


def map_all_bindings(gui, func):
    if not isinstance(gui, components.Component):
        return gui
    changes = {}
    for field in dataclasses.fields(gui):
        value = getattr(gui, field.name)
        if isinstance(value, bind):
            changes[field.name] = func(value)
        elif isinstance(value, (tuple, list)):
            changes[field.name] = type(value)(map_all_bindings(x, func) for x in value)
        elif isinstance(value, components.Component):
            changes[field.name] = map_all_bindings(value, func)
    return dataclasses.replace(gui, **changes)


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


class Repeater(QWidget):
    def __init__(self, gui, model, create_component):
        super().__init__()
        self._gui = gui
        self._model = model
        self._create_component = create_component
        self.layout = QtWidgets.QVBoxLayout(self)
        self.setLayout(self.layout)
        self.item_widgets = []
        model.onchange(self._on_model_change)
        self._update_items()

    def _on_model_change(self, changes):
        if 'items' in changes:
            self._update_items()

    def _update_items(self):
        items = _bind_evaluate(self._model, self._gui.items)

        # Remove widgets
        while len(self.item_widgets) < len(items):
            i = len(self.item_widgets)
            widget = self._create_component(self._gui.template, make_viewmodel_item_proxy(self._model, self._gui.items, i))
            widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            self.layout.addWidget(widget)
            self.item_widgets.append(widget)

        while len(items) < len(self.item_widgets):
            w = self.item_widgets.pop()
            self.layout.removeWidget(w)
            w.setParent(None)
            w.deleteLater()


class PyQtGuiMain:
    _component_handlers = {
        components.Button: Button,
        components.TextBox: TextBox,
        components.ColorPicker: ColorPicker,  
        components.Label: Label,
        components.CheckBox: CheckBox,
        components.Slider: Slider,
        components.Dropdown: Dropdown,
        components.Field: Field,
        components.ControlPanel: ControlPanel,
        components.Group: Group,
        components.HorizontalStack: HorizontalStack,
        components.VerticalStack: VerticalStack,
        components.Image: Image,
        components.MatplotlibFigure: MatplotlibFigure,
        components.Tabs: Tabs,
        components.Repeater: Repeater,
        components.Viewport3D: Viewport3D,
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

    def _fix_3D(self):
        from PyQt5.QtGui import QSurfaceFormat
        fmt = QSurfaceFormat()
        # fmt.setVersion(2, 1)
        fmt.setVersion(3, 3)
        # fmt.setProfile(QSurfaceFormat.CompatibilityProfile)
        print("HERE")
        fmt.setProfile(QSurfaceFormat.ForwardCompatibilityProfile)
        QSurfaceFormat.setDefaultFormat(fmt)

    def run(self):
        self._fix_3D()
        app = QApplication(sys.argv)
        spec, model = self._spec, self._model
        widget = self.create_component(spec, model)
        widget.setWindowTitle("PyQt – Hello App")
        widget.resize(300, 150)
        widget.show()
        app.exec()


class QueueSingleItemMultiplexer(threading.Thread):
    def __init__(self, queue):
        super().__init__()
        self.queue = queue
        self._condition_variables = {}
        self._results = {}
        self._lock = threading.Lock()

    def run(self):
        while True:
            try:
                queue_id, result = self.queue.get(timeout=1)
                if queue_id is None:
                    break  # Exit signal
                with self._lock:
                    if queue_id in self._condition_variables:
                        condition = self._condition_variables.pop(queue_id)
                        self._results[queue_id] = result
                        with condition:
                            condition.notify_all()
                    else:
                        # If no listener is registered, store the result
                        self._results[queue_id] = result
            except multiprocessing.queues.Empty:
                continue

    def get(self, queue_id):
        with self._lock:
            if queue_id in self._results:
                return self._results.pop(queue_id)
            assert queue_id not in self._condition_variables, "A listener is already registered for this queue_id"
            self._condition_variables[queue_id] = condition = threading.Condition()
        with condition:
            while queue_id not in self._results:
                condition.wait()
            result = self._results.pop(queue_id)
        # No need to lock it here
        self._condition_variables.pop(queue_id, None)
        return result


class CallbackProxy:
    registry = {}
    thread_counter = 0
    thread_counter_lock = threading.Lock()

    def __eq__(self, other):
        if isinstance(other, CallbackProxy):
            return self.callback_id == other.callback_id
        return False

    def __hash__(self):
        return hash(self.callback_id)

    def __init__(self, callback_id, callback, queue=None, multiplexer=None):
        self.multiplexer = multiplexer
        self.queue = queue
        self.callback_id = callback_id
        self.registry[self.callback_id] = callback

    def dispatch(self, args, kwargs, *, wrapper=None):
        with self.thread_counter_lock:
            self.thread_counter += 1
            thread = self.thread_counter
        self.queue.put(("call", self.callback_id, args, kwargs, thread, wrapper))
        result, error = self.multiplexer.get(thread)
        if error:
            raise RuntimeError(error)
        return result

    def __call__(self, *args, **kwargs):
        self.dispatch(args, kwargs)


def _compile_pure_function(func):
    import ast
    ast_node = getattr(func, 'ast_node', None)
    if ast_node is None:
        raise ValueError("Function is not a pure function. Please use @pure decorator")
    if isinstance(ast_node, ast.Lambda):
        ast_node = ast.FunctionDef(
            name="set",
            args=ast_node.args,
            body=[ast.Return(value=ast_node.body)],
            decorator_list=[],
        )
    ast_node = ast.fix_missing_locations(ast_node)
    custom_globals = {}
    eval(compile(
        ast.Module(body=[ast_node], type_ignores=[]),
        filename="<ast>",
        mode="exec",
    ), custom_globals)
    return custom_globals[ast_node.name]


def _replace_calls_with_proxies(model, changes):
    # We build a proxy from the model template
    changes = changes.copy()
    for key, value in changes.items():
        if callable(value):
            # We assume a callback here
            callback_id = id(value)
            ast_node = getattr(value, 'ast_node', None)
            value = partial(value, model)
            callback = CallbackProxy(callback_id, value)
            callback.ast_node = ast_node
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
        self._exit_condition = None
        self._model = model
        model.onchange(self._on_model_change_local)
        self._disable_changes = None

    def _on_model_change_local(self, _, changes):
        # Handle model changes if needed
        if self._in_queue is not None and changes != self._disable_changes:
            changes = changes.copy()
            for k, v in changes.items():
                if callable(v):
                    # We assume this is a callback
                    # TODO: handle this more robust!!
                    callback_id = id(v)
                    ast_node = getattr(v, 'ast_node', None)
                    v = partial(v, self._model)
                    changes[k] = CallbackProxy(callback_id, v)
                    changes[k].ast_node = ast_node
            self._in_queue.put(changes)

    def _update_model_local(self, changes):
        # We need to prevent the model from sending back changes
        try:
            self._disable_changes = changes.copy()
            self._model.update(changes)
        finally:
            self._disable_changes = None

    @classmethod
    def _update_model_remote(cls, model, reply_multiplexer, out_queue, changes):
        # Update the model with the received message
        deleted_callbacks = set()
        added_callbacks = set()
        for v in changes.values():
            if isinstance(v, CallbackProxy):
                # If the value is a callback, we need to add it to the registry
                v.queue = out_queue
                v.multiplexer = reply_multiplexer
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
    def _run_app(cls, args, in_queue, out_queue, reply_queue):
        reply_multiplexer = QueueSingleItemMultiplexer(reply_queue)
        reply_multiplexer.start()

        def on_model_change(_, *args):
            if on_model_change_disabled:
                return
            cls._on_model_change_remote(out_queue, *args)

        # We need to disable the update callback on model changes
        def update_model_remote(*args):
            nonlocal on_model_change_disabled
            try:
                on_model_change_disabled = True
                cls._update_model_remote(model, reply_multiplexer, out_queue, *args)
            finally:
                on_model_change_disabled = False

        on_model_change_disabled = False
        spec, initial_state = dill.loads(args)
        model = ViewModel()
        for v in initial_state.values():
            if isinstance(v, CallbackProxy):
                # If the value is a callback, we need to create a proxy
                v.queue = out_queue
                v.multiplexer = reply_multiplexer
        model.update(initial_state)
        model.onchange(on_model_change)

        # Fix OpenGL version
        glFormat = QtOpenGL.QGLFormat()
        glFormat.setVersion(4,1)
        glFormat.setProfile(QtOpenGL.QGLFormat.CoreProfile)
        glFormat.setSampleBuffers(True)
        glFormat.setDefaultFormat(glFormat)

        app = QApplication(sys.argv)
        update_model_thread = MessagingThread(in_queue)
        update_model_thread.message_received.connect(update_model_remote)
        widget = cls.create_component(spec, model)

        widget.show()
        widget.resize(800, 600)
        def close(_=None):
            out_queue.put(("close", None, (), {}))
        widget.destroyed.connect(close)
        update_model_thread.start()
        app.exec()



    def _run_callback_thread_local(self):
        dispatcher = make_async_throttled_dispatcher()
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
                        dispatcher(_update)
                elif call_type == "call":
                    id, args, kwargs, thread, wrapper = rest
                    proxy = CallbackProxy.registry.get(id)
                    try:
                        if not proxy:
                            raise ValueError(f"Callback with ID {id} not found.")
                        if wrapper is not None:
                            wrapper = _wrappers[wrapper]
                            proxy = wrapper(proxy)
                        result = proxy(*args, **kwargs)
                        self._reply_queue.put((thread, (result, None)))
                    except Exception as e:
                        self._reply_queue.put((thread, (None, Exception(f"Error in callback {id}: {e}"))))
                elif call_type == "close":
                    # TODO: handle this better
                    if self._exit_condition is not None:
                        with self._exit_condition:
                            self._exit_condition.notify_all()
                    else:
                        import os, signal
                        os.kill(os.getpid(), signal.SIGINT)
                else:
                    raise ValueError(f"Unknown message type: {call_type}")
            except multiprocessing.queues.Empty:
                continue

    def run(self):
        self._exit_condition = threading.Condition()
        with self._exit_condition:
            self._exit_condition.wait()

    def __enter__(self):
        if self._thread is not None:
            raise RuntimeError("GUI is already initialized.")
        self._in_queue = multiprocessing.Queue()
        self._out_queue = multiprocessing.Queue()
        self._reply_queue = multiprocessing.Queue()
        args = (self._spec, _replace_calls_with_proxies(self._model, self._model.flatten()))
        args = dill.dumps(args)
        self._process = multiprocessing.Process(target=self._run_app, args=(args, self._in_queue, self._out_queue, self._reply_queue))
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
        if self._reply_queue is not None:
            self._reply_queue.put((None, None))
        self._process.join(timeout=1)
        if self._process.is_alive():
            self._process.terminate()
        self._process = None
        if self._thread is not None:
            self._thread.wait()
        self._in_queue = None
        self._out_queue = None
        if hasattr(self, "_exit_condition"):
            with self._exit_condition:
                self._exit_condition.notify_all()
            self._exit_condition = None


# Validate all components are handled
PyQtGuiMain._validate_all_components_handled()
PyQtGui._validate_all_components_handled()
