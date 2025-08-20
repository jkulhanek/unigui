import dataclasses
from typing import ImmutableMapping, Tuple
import types


@dataclasses.dataclass(eq=True, frozen=True)
class Element:
    def serialize(self):
        out = {}
        for field in dataclasses.fields(self):
            value = getattr(self, field.name)
            if isinstance(value, Element):
                out[field.name] = value.serialize()
            elif isinstance(value, (str, int, float, bool)):
                out[field.name] = value
            else:
                raise TypeError(f"Unsupported type {type(value)} for field {field.name}")
        out = vars(self).copy()
        out["__type__"] = self.__class__.__name__


@dataclasses.dataclass(eq=True, frozen=True)
class Button(Element):
    label: str
    disabled: bool = False

    def serialize(self):
        out = super().serialize()
        return out


@dataclasses.dataclass(eq=True, frozen=True)
class Stack(Element):
    components: Tuple[Element, ...] = ()
    vertical: bool = True


class Renderer:
    def __init__(self):
        self._registered_elements = {}

    def register_element(self, element, render_fn):
        if not isinstance(element, Element):
            raise TypeError("Element must be an instance of Element")
        self._registered_elements[element.__class__.__name__] = render_fn

    def transform_list(self, data):
        return "".join(self.transform(item) for item in data)

    def transform_simple_value(self, data):
        assert isinstance(data, (str, int, float, bool)), "Data must be a simple value"
        return str(data)

    def transform(self, data):
        if isinstance(data, Element):
            return self._registered_elements[data.__class__.__name__](data)
        elif isinstance(data, list):
            return self.transform_list(data)
        elif isinstance(data, (str, int, float, bool)):
            return self.transform_simple_value(data)
        else:
            raise TypeError(f"Unsupported type {type(data)} for rendering")


# If you’re on PyQt5, change to:
from PyQt5.QtWidgets import QApplication, QWidget, QLabel, QVBoxLayout, QPushButton


class PyQtRenderer(QWidget):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("PyQt – Hello App")
        self.resize(300, 150)

        # Widgets
        self.label = QLabel("Click the button!")
        self.button = QPushButton("Say hello")
        self.button.clicked.connect(self.say_hello)

        # Layout
        layout = QVBoxLayout()
        layout.addWidget(self.label)
        layout.addWidget(self.button)
        self.setLayout(layout)

    def say_hello(self):
        self.label.setText("Hello, PyQt!")

    def render(self, dom):
        self.show()
        pass



if __name__ == "__main__":
    app = QApplication()
    renderer = PyQtRenderer()
    renderer.render(Button(label="Click Me", disabled=False))
    # renderer.register_element(Button, 
    #                           lambda btn: f"<button label='{btn.label}' {'disabled' if btn.disabled else ''}>{btn.label}</button>")


    app.exec()







