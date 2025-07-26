import ast
import copy
from typing import Generic, TypeVar, Callable, Union, Any, Optional, Set


T = TypeVar('T')
M = TypeVar('M', bound='ViewModel')


class ViewModel:
    def __setattr__(self, name: str, value: T):
        if isinstance(value, setter_callback):
            value = copy.copy(value)
            # If the value is a setter_callback, we need to set the model
            value.model = self
        if name.startswith('_'):
            # Skip private attributes
            super().__setattr__(name, value)
            return

        self.update({name: value})

    def onchange(self, callback: Optional[Callable[[M, Set[str]], None]] = None):
        self._callbacks.append(callback)

    def flatten(self):
        values = {}
        for k, v in vars(self).items():
            if k.startswith('_'):
                continue
            values[k] = v
        return values

    def update(self, changes):
        old_values = {}
        for key, value in changes.items():
            old_values[key] = getattr(self, key, None)
            super().__setattr__(key, value)

        # Notify all callbacks that the value has changes
        if not hasattr(self, '_callbacks'):
            super().__setattr__('_callbacks', [])
        for callback in self._callbacks:
            callback(changes)
        return old_values


def _get_ast_lambda(idx=0):
    # First we get the calling frame to inspect the function signature
    import inspect
    from executing import Source
    frame = inspect.currentframe().f_back.f_back
    lambda_node = Source.executing(frame).node.args[idx]
    # .args[idx]
    # Now we have the getter 
    assert isinstance(lambda_node, ast.Lambda), "Expected a lambda function for the getter callback."
    return lambda_node

def _getter_to_setter(getter_node):
    error = "Failed to invert callback for twoway binding. Please provide a setter callback."
    if not isinstance(getter_node, ast.Lambda):
        raise ValueError(error)
    getter = getter_node.body
    if not isinstance(getter, ast.Attribute):
        raise ValueError(error)
    # Setter is a call to setattr
    setter = ast.Call(
        func=ast.Name('setattr', ctx=ast.Load()),
        args=[
            getter.value,
            ast.Constant(value=getter.attr),
            ast.Name(id='v', ctx=ast.Load())
        ],
        keywords=[],
    )
    setter_lambda = ast.Lambda(
        args=ast.arguments(
            args=[
                getter_node.args.args[0],
                ast.arg(arg='v', annotation=None),
            ],
            posonlyargs=[],
            kwonlyargs=[],
            kw_defaults=[],
            defaults=[],
        ),
        body=setter,
    )
    setter_lambda = ast.fix_missing_locations(setter_lambda)
    return setter_lambda


def _compile_lambda(lambda_node: ast.Lambda) -> Callable[[M, T], None]:
    custom_globals = copy.copy(globals())
    return eval(compile(
        ast.Expression(body=lambda_node),
        filename="<ast>",
        mode="eval",
    ))


def _try_invert_callback() -> Callable[[M, T], None]:
    # First we get the calling frame to inspect the function signature
    import inspect
    import ast
    from executing import Source
    frame = inspect.currentframe().f_back.f_back
    lambda_node = Source.executing(frame).node.args[0]
    # Now we have the getter 
    error = "Failed to invert callback for twoway binding. Please provide a setter callback."
    if not isinstance(lambda_node, ast.Lambda):
        raise ValueError(error)
    getter = lambda_node.body
    if not isinstance(getter, ast.Attribute):
        raise ValueError(error)
    getter = copy.copy(getter)
    getter.ctx = ast.Store()
    setter_a = ast.FunctionDef(
        name='__set',
        args=ast.arguments(
            args=[
                lambda_node.args.args[0],
                ast.arg(arg='value', annotation=None),
            ],
            posonlyargs=[],
            kwonlyargs=[],
            kw_defaults=[],
            defaults=[],
        ),
        body=[ast.Assign(
            [getter], 
            ast.Name(id='value', ctx=ast.Load()),
        )],
        decorator_list=[],
    )
    setter_a = ast.fix_missing_locations(setter_a)
    custom_globals = copy.copy(globals())
    eval(compile(
        ast.Module(body=[setter_a], type_ignores=[]),
        filename="<ast>",
        mode="exec",
    ), custom_globals)
    setter = custom_globals['__set']
    return setter


class setter_callback(Generic[M]):
    def __init__(self, callback: Callable[[M], None]):
        self.setter_ast = _get_ast_lambda(0)
        self._callback = callback
        self.model = None

    def __call__(self):
        # Call the setter callback with the model and value
        self._callback(self.model)


class bind(Generic[M, T]):
    def __init__(self, callback: Callable[[M], T], setter_callback: Callable[[M, T], None] = None):
        self.getter_ast = _get_ast_lambda(0)
        self._callback = callback
        self._twoway = bool(setter_callback)
        if setter_callback is True:
            self.setter_ast = _getter_to_setter(self.getter_ast)
            setter_callback = _compile_lambda(self.setter_ast)
        elif setter_callback is not None:
            self.setter_ast = _get_ast_lambda(1)
        self._setter_callback = setter_callback

    @property
    def twoway(self) -> bool:
        return self._twoway

    def __call__(self, model: M, value: Optional[T] = None) -> T:
        if value is not None:
            # Setter callback
            if not self._setter_callback:
                raise ValueError("Setter callback is not defined for this bind")
            self._setter_callback(model, value)
            return value
        else:
            # Getter callback
            return self._callback(model)


Bindable = Union[T, 'bind[Any, T]']
