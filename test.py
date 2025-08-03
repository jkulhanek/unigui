import dataclasses
from typing import Callable
from unigui._viewmodel import ViewModel, bind, setter_callback
from unigui._components import Button, Panel, Group, Label, CheckBox, Dropdown, Field, Slider, TextBox
from unigui._qt import PyQtGui
# from unigui._viser import ViserGui
from unigui.web._web import WebGui


@dataclasses.dataclass
class CustomVM(ViewModel):
    text: str = "HI"
    sub: str = "sub text"
    onclick: Callable[[], None] = None
    checked: bool = True
    number: int = 42
    options: list[str] = dataclasses.field(default_factory=lambda: ["Option 1", "Option 2", "Option 3"])


if __name__ == "__main__":
    model = CustomVM()
    spec = Panel(children=[
        Label(text=bind(lambda x: f'{x.text}: {x.number}, {x.checked}')),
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
                         disabled=bind(lambda x: not x.checked)),
            hint=bind(lambda x: f"Enter {x.text} here"),
        ),
        Panel(children=[
            Button(label=bind(lambda x: x.sub), 
                   disabled=False,
                   onclick=bind(lambda x: x.onclick)),
            Label(text=bind(lambda x: x.sub)),
        ]),
    ])

    model.text = "test passed"
    model.onclick = lambda: print("Button clicked!")
    # model.onclick = setter_callback(lambda x: setattr(x, 'text', "Button clicked!"))

    # with ViserGui(spec, model) as gui:
    # with PyQtGui(spec, model) as gui:
    with WebGui(spec, lambda: model, port=8080) as gui:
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
            # model.onclick = lambda: print("Button clicked " + str(_))
            # model.onclick = setter_callback(lambda x: setattr(x, 'text', "Button clicked passed!"))
            print(model.number)

