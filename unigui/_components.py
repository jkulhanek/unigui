import dataclasses
from typing import List, Callable
from ._viewmodel import Bindable


@dataclasses.dataclass(eq=True, frozen=True)
class Component:
    pass

@dataclasses.dataclass(eq=True, frozen=True)
class Label(Component):
    text: Bindable[str]
    visible: Bindable[bool] = True


@dataclasses.dataclass(eq=True, frozen=True)
class Panel(Component):
    children: list[Component] = dataclasses.field(default_factory=list)


@dataclasses.dataclass(eq=True, frozen=True)
class TextBox(Component):
    text: Bindable[str] = ""
    disabled: Bindable[bool] = False


@dataclasses.dataclass(eq=True, frozen=True)
class Dropdown(Component):
    options: Bindable[List[str]] = dataclasses.field(default_factory=list)
    value: Bindable[str] = None
    disabled: Bindable[bool] = False


@dataclasses.dataclass(eq=True, frozen=True)
class Field(Component):
    label: Bindable[str]
    input: Component
    hint: Bindable[str] = ""


@dataclasses.dataclass(eq=True, frozen=True)
class Slider(Component):
    min: Bindable[int] = 0
    max: Bindable[int] = 100
    value: Bindable[int] = 50
    disabled: Bindable[bool] = False


@dataclasses.dataclass(eq=True, frozen=True)
class CheckBox(Component):
    label: Bindable[str] = ""
    checked: Bindable[bool] = False
    disabled: Bindable[bool] = False


@dataclasses.dataclass(eq=True, frozen=True)
class Group(Component):
    label: Bindable[str] = ""
    children: List[Component] = dataclasses.field(default_factory=list)


@dataclasses.dataclass(eq=True, frozen=True)
class Button(Component):
    label: Bindable[str]
    disabled: Bindable[bool] = False
    onclick: Bindable[Callable[[], None]] = None

    def serialize(self):
        out = super().serialize()
        return out

__all__ = [
    "Component",
    "Label",
    "Panel",
    "TextBox",
    "Dropdown",
    "Field",
    "Slider",
    "CheckBox",
    "Group",
    "Button"
]
