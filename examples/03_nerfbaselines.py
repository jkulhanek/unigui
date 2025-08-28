import copy
from contextlib import ExitStack
import sys, os
sys.path.append(os.path.dirname(os.path.dirname(__file__)))
from unigui import _components as components
from unigui._viewmodel import ViewModel, bind, pure


class ViewerViewModel(ViewModel):
    render_resolution: int = 512
    prerender_resolution: int = 128
    prerender_enabled: bool = False
    control_type: str = "orbit"
    render_fov: int = 60
    has_renderer: bool = True

    render_appearance_train_index: int = 0
    render_appearance_train_index_options: list[tuple[int, str]] = []
    output_types: list[str] = ["color"]
    output_type: str = "color"


def NumberSlider(min, max, value):
    return components.HorizontalStack([
        components.Slider(min=min, max=max, value=value),
        components.TextBox(text=value),
    ], sizes=['2fr', '1fr'])


gui_spec = components.HorizontalStack([
    components.Tabs([
        components.Tab(label="Control", children=[
            components.Field("Control type", components.Dropdown(["orbit", "fps"], value=bind(lambda x: x.control_type, True))),
            components.Group("Render options", [
                components.Field("Max resolution", NumberSlider(min=32, max=2048, value=bind(lambda x: x.render_resolution, True))),
                components.Field("Pre-render", components.CheckBox(
                    checked=bind(lambda x: x.prerender_enabled, True)), 
                    hint="Renders faster at lower res. when moving.",
                    visible=bind(lambda x: x.has_renderer)),
                components.Field("Pre-render res.", NumberSlider(
                    min=1, max=512, value=bind(lambda x: x.prerender_resolution, True)),
                    visible=bind(lambda x: x.prerender_enabled)),
                components.Field("FOV", NumberSlider(
                    min=10, max=175, value=bind(lambda x: x.render_fov, True))),
                components.Field("Appearance", components.Dropdown(
                    options=bind(lambda x: x.render_appearance_train_index_options, True),
                    value=bind(lambda x: x.render_appearance_train_index, True)),
                    hint="Appearance of one of the train image. This is only supported by some methods/datasets."),
                components.Field("Output type", components.Dropdown(
                    options=bind(lambda x: x.output_types),
                    value=bind(lambda x: x.output_type, True))),

            ]),
        ]),
        components.Tab(label="Trajectory", children=[
            components.Label(text="This is the second tab"),
            components.Button(label="Click Me Too", onclick=lambda _: print("Button in Tab 2 clicked!")),
        ]),
        components.Tab(label="Info", children=[
            components.Label(text="This is the second tab"),
            components.Button(label="Click Me Too", onclick=pure(lambda _: print("Button in Tab 2 clicked!"))),
        ]),
    ])
])


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Unigui Example")
    parser.add_argument("--backend", choices=["viser", "qt", "web", "web-static"], default="web")
    args = parser.parse_args()

    model = ViewerViewModel()
    with ExitStack() as stack:
        if args.backend == "viser":
            from unigui._viser import ViserGui
            gui = stack.enter_context(ViserGui(gui_spec, lambda: copy.deepcopy(model)))
        elif args.backend == "qt":
            from unigui._qt import PyQtGui
            gui = stack.enter_context(PyQtGui(gui_spec, model))
        elif args.backend == "web":
            from unigui.web._web import WebGui
            gui = stack.enter_context(WebGui(gui_spec, lambda: model, port=8080))
        elif args.backend == "web-static":
            from unigui.web._web_static import WebGui
            gui = stack.enter_context(WebGui(gui_spec, lambda: model, port=8080))
        else:
            raise ValueError("Unknown backend specified")

        for _ in range(100):
            import time
            time.sleep(10)
