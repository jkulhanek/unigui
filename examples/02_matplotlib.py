import copy
import argparse
import dataclasses
from contextlib import ExitStack
from functools import partial
from typing import Callable, Any
import sys, os
sys.path.append(os.path.dirname(os.path.dirname(__file__)))
from unigui._viewmodel import ViewModel, bind, function_dependencies
from unigui import _components as components
from unigui._components import Button, ControlPanel, Group, Label, CheckBox, Dropdown, Field, Slider, TextBox, SidebarLayout, Image, frozendict, VerticalStack, HorizontalStack
from unigui import _components as components


def _test():
    import matplotlib.figure
    import matplotlib.backends.backend_agg as backend_agg
    figure = matplotlib.figure.Figure()
    canvas = backend_agg.FigureCanvasAgg(figure)
    figure.set_canvas(canvas)
    canvas.figure = figure

    from matplotlib import pyplot as plt
    with plt.style.context('dark_background'):
        ax = figure.subplots()
        ax.plot([1, 2, 3], [4, 5, int(8)/10], color='r', marker='o')
        ax.set_title('title')

    # Set correct canvas size
    import time;start_time = time.time()
    canvas.draw()
    import os
    print(time.time() - start_time, "seconds to draw figure", os.getpid())
    # create a buffer using the image bounding box





class CustomVM(ViewModel):
    title: str = "Test Plot"
    onclick: Callable[[], None] = None
    checked: bool = True
    number: int = 42
    options: list[str] = ["Option 1", "Option 2", "Option 3"]
    color: str = "#ff0000"
    size: tuple[int, int] = (100, 100)

    def test(self):
        print("test method called")

    @function_dependencies()
    def draw_plot(self, fig):
        # Draw a simple plot using matplotlib, use fig figure
        import matplotlib.figure
        from matplotlib import pyplot as plt

        with plt.style.context('dark_background'):
            if fig is None: fig = matplotlib.figure.Figure()
            ax = fig.subplots()
            ax.plot([1, 2, 3], [4, 5, int(self.number)/10], color=self.color, marker='o')
            ax.set_title(self.title)
        return fig

import threading, builtins
ALLOWED_THREAD = threading.get_ident()

def _thread_guard(func):
    def wrapper(*a, **k):
        if threading.get_ident() != ALLOWED_THREAD:
            raise RuntimeError("Matplotlib used outside render thread")
        return func(*a, **k)
    return wrapper

# install once inside the render thread, after importing matplotlib
# (put this inside render_thread right after importing pyplot)
def install_guard():
    import matplotlib.artist as artist
    artist.Artist.draw = _thread_guard(artist.Artist.draw)

# call install_guard() in the render thread after pyplot import
install_guard()


def main():

    parser = argparse.ArgumentParser(description="Unigui Example")
    parser.add_argument("--backend", choices=["viser", "qt", "web"], default="web")
    args = parser.parse_args()

    model = CustomVM()
    spec = HorizontalStack([
        components.MatplotlibFigure(
            render=bind(lambda x: x.draw_plot),
        ),
        ControlPanel(children=[
            Field(
                label="Last number",
                input=Slider(
                    min=0,
                    max=60,
                    value=bind(lambda x: x.number, True),
                ),
            ),
            Field(
                label="Color",
                input=components.ColorPicker(value=bind(lambda x: x.color, True)),
            ),
            Field(
                label="Title",
                input=TextBox(text=bind(lambda x: x.title, True)),
            ),
        ]),
    ], sizes=['1fr', '300px'])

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

        import psutil, os, time
        p = psutil.Process(os.getpid())
        t0 = {t.id: t.user_time + t.system_time for t in p.threads()}
        try:
            for _ in range(100):
                import time
                time.sleep(10)
                model.text = "test passed " + str(_)
                # model.onclick = lambda: print("Button clicked " + str(_))
                # model.onclick = setter_callback(lambda x: setattr(x, 'text', "Button clicked passed!"))
                print(model.number)
        finally:
            t1 = {t.id: t.user_time + t.system_time for t in p.threads()}
            deltas = {tid: t1.get(tid,0)-t0.get(tid,0) for tid in t1}
            print(sorted(deltas.items(), key=lambda kv: kv[1], reverse=True))


if __name__ == "__main__":
    # Print PID
    print(os.getpid())
    main()

