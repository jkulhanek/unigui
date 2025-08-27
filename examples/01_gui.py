import copy
import argparse
import dataclasses
from contextlib import ExitStack
from functools import partial
from typing import Callable, Any
import sys, os
sys.path.append(os.path.dirname(os.path.dirname(__file__)))
from unigui._viewmodel import ViewModel, bind, setter_callback, computed_property, function_dependencies
from unigui._components import Button, ControlPanel, Group, Label, CheckBox, Dropdown, Field, Slider, TextBox, SidebarLayout, Image, frozendict, VerticalStack, HorizontalStack
from unigui import _components as components


class CustomVM(ViewModel):
    text: str = "HI"
    sub: str = "sub text"
    onclick: Callable[[], None] = None
    checked: bool = True
    number: int = 42
    options: list[str] = ["Option 1", "Option 2", "Option 3"]
    size: tuple[int, int] = (100, 100)
    selected_tab: int = 1

    def test(self):
        print("test method called")

    @computed_property(dependencies=("size", "selected_tab"), asynchronous=True)
    def bitmap(self):
        w, h = self.size
        selected_tab = self.selected_tab

        # Draw a red circle to blue background using PIL
        from PIL import Image, ImageDraw
        rgb = bytearray(w * h * 3)
        img = Image.new("RGBA", (w, h), (0, 0, 255))
        draw = ImageDraw.Draw(img)
        draw.ellipse((0, 0, w, h), fill=(255, int(selected_tab)*120, 0))
        img_rgb = img.convert("RGBA")
        rgb[:] = img_rgb.tobytes()
        return components.Bitmap((w, h), rgb)


if __name__ == "__main__":

    parser = argparse.ArgumentParser(description="Unigui Example")
    parser.add_argument("--backend", choices=["viser", "qt", "web"], default="web")
    args = parser.parse_args()

    model = CustomVM()
    spec = HorizontalStack([
        Image(
            bitmap=bind(lambda x: x.bitmap),
            size=bind(lambda x: x.size, True),
        ),
        components.Tabs(
            selected=bind(lambda x: x.selected_tab, True),
            children=[components.Tab(label="Tab 1", children=[
                Label(text=bind(lambda x: f'{x.text}: {x.number}, {x.checked} {x.size}')),
                Group(
                    label=bind(lambda x: x.text),
                    children=[
                        Label(text=bind(lambda x: f'{x.text}: {x.number}, {x.checked}')),
                        Button(label=bind(lambda x: x.text), disabled=False, onclick=lambda: print("first clicked!")),
                        CheckBox(checked=True, disabled=False),
                        CheckBox(checked=bind(lambda x: x.checked, True), disabled=False),
                    ]
                ),
                Dropdown(
                    options=bind(lambda x: x.options),
                    value=bind(lambda x: x.sub, True),
                ),
                Field(
                    label="slider",
                    input=Slider(
                        min=0,
                        max=100,
                        value=bind(lambda x: x.number, True),
                    ),
                    hint=bind(lambda x: f"Set {x.text} here"),
                ),
                Field(
                    label=bind(lambda x: x.text),
                    input=TextBox(text=bind(lambda x: x.text, True)),
                    hint=bind(lambda x: f"Enter {x.text} here"),
                ),
                Field(
                    label=bind(lambda x: x.text),
                    input=Button(label=bind(lambda x: x.text, True),
                                 onclick=bind(lambda x: x.test),
                                 disabled=bind(lambda x: not x.checked)),
                    hint=bind(lambda x: f"Enter {x.text} here"),
                ),
                ControlPanel(children=[
                    Button(label=bind(lambda x: x.sub), 
                           disabled=False,
                           onclick=bind(lambda x: x.onclick)),
                    Label(text=bind(lambda x: x.sub)),
                ]),
            ]),
            components.Tab(label="Tab 2", children=[
                Label(text="This is the second tab"),
                Button(label="Click Me", onclick=lambda: print("Button in Tab 2 clicked!")),
            ]),
        ]),
    ])

    model.text = "test passed"
    model.onclick = lambda: print("Button clicked!")
    # model.onclick = setter_callback(lambda x: setattr(x, 'text', "Button clicked!"))

    with ExitStack() as stack:
        if args.backend == "viser":
            from unigui._viser import ViserGui
            gui = stack.enter_context(ViserGui(spec, lambda: copy.deepcopy(model)))
        elif args.backend == "qt":
            from unigui._qt import PyQtGui
            gui = stack.enter_context(PyQtGui(spec, model))
        elif args.backend == "web":
            from unigui.web._web import WebGui
            gui = stack.enter_context(WebGui(spec, lambda: model, port=8080))
        else:
            raise ValueError("Unknown backend specified")

        # with ViserGui(spec, model) as gui:
        # with PyQtGui(spec, model) as gui:
        # with WebGui(spec, lambda: model, port=8080) as gui:

        # widget = gui.create_component(spec, model)
        # widget.setWindowTitle("PyQt – Hello App")
        # widget.resize(300, 150)
        # widget.show()
        # renderer.register_element(Button, 
        #                           lambda btn: f"<button label='{btn.label}' {'disabled' if btn.disabled else ''}>{btn.label}</button>")

        # gui._app.exec()
        for _ in range(100):
            import time
            time.sleep(10)
            model.text = "test passed " + str(_)
            model.selected_tab = _ % 2
            # model.onclick = lambda: print("Button clicked " + str(_))
            # model.onclick = setter_callback(lambda x: setattr(x, 'text', "Button clicked passed!"))
            print(model.number)
