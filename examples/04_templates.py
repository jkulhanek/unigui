import copy
import argparse
import dataclasses
from contextlib import ExitStack
from functools import partial
from typing import Callable, Any
import sys, os
sys.path.append(os.path.dirname(os.path.dirname(__file__)))
from unigui._viewmodel import ViewModel, bind
from unigui import _components as components


class VM(ViewModel):
    items: list[str] = dataclasses.field(default_factory=lambda: [f"Item {i}" for i in range(1)])
    num_items: int = 1


if __name__ == "__main__":

    parser = argparse.ArgumentParser(description="Unigui Example")
    parser.add_argument("--backend", choices=["viser", "qt", "web"], default="web")
    args = parser.parse_args()

    model = VM()

    @model.onchange
    def _(model, changes):
        if 'num_items' in changes:
            n = model.num_items
            new_items = model.items[:n] + [f"Item {i}" for i in range(len(model.items), n)]
            model.items = new_items

    spec = components.ControlPanel(
        children=[
            components.Slider(min=1, max=10, value=bind(lambda x: x.num_items, True)),
            components.Group(label="Simple list", children=[
                components.Repeater(
                    items=bind(lambda x: x.items, True),
                    template=components.HorizontalStack([
                        components.TextBox(text=bind(lambda x: x.item, True)),
                        components.Button(label=bind(lambda x: x.item)),
                    ]),
                ),
            ]),
            components.Group(label="Simple list", children=[
                components.Repeater(
                    items=bind(lambda x: x.items, True),
                    template=components.HorizontalStack([
                        components.TextBox(text=bind(lambda x: x.item, True)),
                        components.Button(label=bind(lambda x: x.item)),
                    ]),
                ),
            ]),
        ])

    with ExitStack() as stack:
        if args.backend == "viser":
            from unigui._viser import ViserGui
            gui = stack.enter_context(ViserGui(spec, lambda: model))
        elif args.backend == "qt":
            from unigui._qt import PyQtGui
            gui = stack.enter_context(PyQtGui(spec, model))
        elif args.backend == "web":
            from unigui.web._web import WebGui
            gui = stack.enter_context(WebGui(spec, lambda: model, port=8080))
        else:
            raise ValueError("Unknown backend specified")

        gui.run()
