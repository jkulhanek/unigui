import dataclasses
from typing import List, Callable, Mapping, Any, Tuple, Protocol, Optional, runtime_checkable, Literal, Union
from ._viewmodel import Bindable


class Bitmap:
    def __init__(self, size, rgba):
        self.size = size
        self.rgba = rgba

    def get_size(self): return self.size
    def get_bitmap_rgba_uint8(self): return memoryview(self.rgba)


@dataclasses.dataclass(eq=True, frozen=True)
class Component:
    pass


@dataclasses.dataclass(eq=True, frozen=True)
class Layout(Component):
    """
    Base class for all layout components.
    """
    pass


@dataclasses.dataclass(eq=True, frozen=True)
class MenuItem:
    label: Bindable[str]
    """Text label for the menu item."""
    action: Optional[Bindable[Callable[[], None]]] = None
    """Action to perform when the menu item is clicked."""
    disabled: Bindable[bool] = False
    """Whether the menu item is disabled."""


@dataclasses.dataclass(eq=True, frozen=True)
class SidebarLayout(Layout):
    """
    Represents a layout with a sidebar on the right and a main content area.
    """
    sidebar: Component
    """Sidebar with main controls"""
    main: Component
    """Main content area, typically a visualization or main view."""
    title: str = ""
    """Application title."""
    menu: Optional[List[MenuItem]] = None


@dataclasses.dataclass(eq=True, frozen=True)
class Label(Component):
    text: Bindable[str]
    visible: Bindable[bool] = True
    

SizeUnit = Literal['px', 'fr']
Size = Tuple[int, SizeUnit]


@dataclasses.dataclass(eq=True, frozen=True)
class HorizontalStack(Component):
    children: list[Component] = dataclasses.field(default_factory=list)
    sizes: Optional[List[Size]] = None
    # TODO: Validate sizes


@dataclasses.dataclass(eq=True, frozen=True)
class VerticalStack(Component):
    children: list[Component] = dataclasses.field(default_factory=list)


@dataclasses.dataclass(eq=True, frozen=True)
class ControlPanel(Component):
    children: list[Component] = dataclasses.field(default_factory=list)


@dataclasses.dataclass(eq=True, frozen=True)
class TextBox(Component):
    text: Bindable[str] = ""
    disabled: Bindable[bool] = False
    visible: Bindable[bool] = True
    

@dataclasses.dataclass(eq=True, frozen=True)
class ColorPicker(Component):
    value: Bindable[str] = ""
    disabled: Bindable[bool] = False
    visible: Bindable[bool] = True


@dataclasses.dataclass(eq=True, frozen=True)
class Dropdown(Component):
    options: Bindable[List[str]] = dataclasses.field(default_factory=list)
    value: Bindable[str] = None
    disabled: Bindable[bool] = False
    visible: Bindable[bool] = True


@dataclasses.dataclass(eq=True, frozen=True)
class Field(Component):
    label: Bindable[str]
    input: Component
    hint: Bindable[str] = ""
    visible: Bindable[bool] = True


@dataclasses.dataclass(eq=True, frozen=True)
class Slider(Component):
    min: Bindable[int] = 0
    max: Bindable[int] = 100
    value: Bindable[int] = 50
    disabled: Bindable[bool] = False
    visible: Bindable[bool] = True


@dataclasses.dataclass(eq=True, frozen=True)
class CheckBox(Component):
    label: Bindable[str] = ""
    checked: Bindable[bool] = False
    disabled: Bindable[bool] = False
    visible: Bindable[bool] = True


@dataclasses.dataclass(eq=True, frozen=True)
class Group(Component):
    label: Bindable[str] = ""
    children: List[Component] = dataclasses.field(default_factory=list)


@dataclasses.dataclass(eq=True, frozen=True)
class Button(Component):
    label: Bindable[str]
    disabled: Bindable[bool] = False
    onclick: Bindable[Callable[[], None]] = None
    visible: Bindable[bool] = True

    def serialize(self):
        out = super().serialize()
        return out


@dataclasses.dataclass(eq=True, frozen=True)
class Image(Component):
    bitmap: Any = None
    size: Optional[Tuple[int, int]] = None


@dataclasses.dataclass(eq=True, frozen=True)
class MatplotlibFigure(Component):
    render: Bindable[Callable[[], Bitmap]]


@dataclasses.dataclass(eq=True, frozen=True)
class Viewport3D(Component):
    render: Bindable[Callable]


@dataclasses.dataclass(eq=True, frozen=True)
class Tab:
    label: Bindable[str]
    children: List[Component] = dataclasses.field(default_factory=list)


@dataclasses.dataclass(eq=True, frozen=True)
class Tabs(Component):
    children: List[Tab] = dataclasses.field(default_factory=list)
    selected: Bindable[int] = 0


@dataclasses.dataclass(eq=True, frozen=True)
class Repeater(Component):
    template: Component
    items: Bindable[List[Any]] = dataclasses.field(default_factory=list)


class frozendict(Mapping):
    def __init__(self, *args, **kwargs):
        self._dict = dict(*args, **kwargs)

    def items(self): return self._dict.items()
    def keys(self): return self._dict.keys()
    def values(self): return self._dict.values()
    def __getitem__(self, key): return self._dict[key]
    def __len__(self): return len(self._dict)
    def __iter__(self): return iter(self._dict)
    def __repr__(self): return f"frozendict({self._dict})"
    def __str__(self): return str(self._dict)

    def __hash__(self):
        return hash(tuple(sorted(self._dict.items())))

    def __eq__(self, other):
        if not isinstance(other, frozendict):
            return False
        return dict(self) == dict(other)



__all__ = [
    "Component",
    "Label",
    "ControlPanel",
    "TextBox",
    "Dropdown",
    "Field",
    "Slider",
    "CheckBox",
    "Group",
    "Button",
    "HorizontalStack",
    "VerticalStack",
    "Image",
]
