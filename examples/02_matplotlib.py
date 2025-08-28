import copy
import argparse
from contextlib import ExitStack
import sys, os
sys.path.append(os.path.dirname(os.path.dirname(__file__)))
from unigui._viewmodel import ViewModel, bind, function_dependencies
from unigui import _components as components
from unigui._components import ControlPanel, Field, Slider, TextBox, HorizontalStack
from unigui import _components as components


class CustomVM(ViewModel):
    title: str = "Test Plot"
    checked: bool = True
    number: int = 42
    options: list[str] = ["Option 1", "Option 2", "Option 3"]
    color: str = "#ff0000"
    size: tuple[int, int] = (100, 100)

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
        gui.run()



if __name__ == "__main__":
    main()

