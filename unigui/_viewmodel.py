import ast
import inspect
import copy
from functools import partial
import threading
from typing import Generic, TypeVar, Callable, Union, Any, Optional, Set


T = TypeVar('T')
M = TypeVar('M', bound='ViewModel')


def function_dependencies(dependencies=None):
    def wrap(fn):
        _dependencies = dependencies
        if _dependencies is None:
            # Detect dependencies using ast
            from executing import Source
            frame = inspect.currentframe().f_back
            function_ast = Source.executing(frame).node
            assert function_ast.args.args[0].arg == "self", "First argument of the function must be 'self'" 
            _dependencies = set()
            # Now, detect the dependencies
            for node in ast.walk(function_ast):
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self":
                    # This is an attribute access, add it to dependencies
                    _dependencies.add(node.attr)
        else:
            _dependencies = set(dependencies)
        def getter(self):
            return partial(fn, self)
        return computed_property(getter, dependencies=_dependencies)
    return wrap


def _make_sync_callback():
    lock = threading.Lock()
    next_condition = threading.Condition(lock)
    is_running = False
    will_run_index = 0

    def call(fn, *args, **kwargs):
        nonlocal is_running, will_run_index
        # If is_running is False, we can call the function immediately
        with lock:
            call_index = will_run_index
            will_run_index += 1
            _was_running, is_running = is_running, True

        # If is_running was True, we will notify the next call so that it skips
        print("wr", _was_running)
        if _was_running:
            # First, we notify the other calls to skip their execution
            with lock:
                next_condition.notify_all()

            # Now, we wait for our own notification
            with next_condition:
                while is_running and will_run_index == call_index:
                    # We wait until we are notified that the function has finished
                    # or that we are the next one to run
                    next_condition.wait()
            # If we are here, it means we were notified that the function has finished
            if will_run_index != call_index:
                # If will_run_index has changed, it means we are not the next one to run
                return None
        try:
            return fn(*args, **kwargs)
        finally:
            with lock:
                is_running = False
                next_condition.notify_all()
    return call


class computed_property(Generic[M, T]):
    def __init__(self, 
                 getter: Callable[[M], T]=None, 
                 dependencies: Set[str]=None):
        self.getter = getter
        self.dependencies = set(dependencies)
        self._cache = None

    def __new__(cls, arg0=None, dependencies=None, *, getter=None, **kwargs):
        if arg0 is not None:
            if callable(arg0):
                getter = arg0
            else:
                dependencies = arg0
        if dependencies is not None:
            dependencies = set(dependencies)
        if getter is None:
            def init(getter):
                obj = object.__new__(cls)
                obj.__init__(getter, dependencies, **kwargs)
                return obj
            return init
        obj = super().__new__(cls)
        obj.__init__(getter, dependencies, **kwargs)
        return obj

    def __get__(self, instance: M, owner: type) -> T:
        if instance is None:
            return self
        new_request = tuple((name, getattr(instance, name)) for name in self.dependencies)
        if self._cache is None or new_request != self._cache[0]:
            # If the cache is empty or the dependencies have changed, recompute
            self._cache = (new_request, self.getter(instance))
        return self._cache[1]

    def __set__(self, instance: M, value: T):
        raise AttributeError("Cannot set a computed property")


class ViewModel(object):
    def __init__(self):
        # Copy values from annotations to instance attributes
        cls = type(self)
        for name, _ in cls.__annotations__.items():
            if name.startswith('_'):
                # Skip private attributes
                continue
            value = getattr(cls, name, None)
            if isinstance(value, computed_property):
                continue
            setattr(self, name, value)

    def __setattr__(self, name: str, value: T):
        if isinstance(value, setter_callback):
            value = copy.copy(value)
            # If the value is a setter_callback, we need to set the model
            value.model = self
        if name.startswith('_'):
            # Skip private attributes
            object.__setattr__(self, name, value)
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

        # Add computed properties
        for name, prop in vars(self.__class__).items():
            if not isinstance(prop, computed_property):
                continue
            values[name] = getattr(self, name)

        # Add local methods
        for name, value in vars(self.__class__).items():
            if callable(value) and not name.startswith('_') and not isinstance(value, computed_property):
                values[name] = getattr(self, name)
        return values

    def _get_sorted_computed_properties(self):
        computed_properties = [(name, x, x.dependencies) for name, x in vars(self.__class__).items() if isinstance(x, computed_property)]
        computed_properties_names = set(name for name, _, _ in computed_properties)
        computed_properties = [
            (name, x, dependencies.intersection(computed_properties_names))
            for name, x, dependencies in computed_properties
        ]
        out = []
        while computed_properties:
            for i, (name, prop, deps) in enumerate(computed_properties):
                if not deps:
                    out.append((name, prop))
                    del computed_properties[i]
                    break
            else:
                raise ValueError("Circular dependency detected in computed properties")
        return out

    def update(self, changes):
        computed_properties = self._get_sorted_computed_properties()
        old_computed_values = {
            name: getattr(self, name) for name, _ in computed_properties
        }

        old_values = {}
        for key, value in changes.items():
            old_value = getattr(self, key, None)
            old_values[key] = old_value
            object.__setattr__(self, key, value)

        for name, prop in self._get_sorted_computed_properties():
            if prop.dependencies.intersection(changes.keys()):
                # If any of the dependencies have changed, recompute the property
                new_value = getattr(self, name)
                if new_value != old_computed_values[name]:
                    # If the computed property value has changed, update it
                    old_values[name] = old_computed_values[name]
                    changes[name] = new_value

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
    lambda_node = copy.deepcopy(lambda_node)
    print(lambda_node)

    bound_arg_names = set(arg.arg for arg in lambda_node.args.args)
    default_bounds = {}
    class Transformer(ast.NodeTransformer):
        def visit_Name(self, node: ast.Name):
            if isinstance(node.ctx, ast.Load) and node.id not in bound_arg_names:
                # Replace 'self' with the first argument of the function
                if node.id in default_bounds:
                    return default_bounds[node.id]
                elif node.id in frame.f_locals:
                    return ast.Constant(frame.f_locals[node.id])
                elif node.id in frame.f_globals:
                    return ast.Constant(frame.f_globals[node.id])
                else:
                    raise ValueError(f"Variable '{node.id}' not found in frame locals or globals.")
            return node
    default_bounds = {
        name.arg: Transformer().visit(value) for name, value in zip(lambda_node.args.args[-len(lambda_node.args.defaults):], lambda_node.args.defaults)
    }
    for k in default_bounds:
        bound_arg_names.remove(k)
    lambda_node = Transformer().visit(lambda_node)
    # Remove arguments with defaults
    lambda_node.args = ast.arguments(
        args=[arg for arg in lambda_node.args.args if arg.arg in bound_arg_names],
        kwargs={},
        posonlyargs=[],
        kwonlyargs=[],
        kw_defaults=[],
        defaults=[],
    )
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
    lambda_node = ast.fix_missing_locations(lambda_node)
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
    def __init__(self, getter: Callable[[M], T], setter: Callable[[M, T], None] = None, getter_ast=None, setter_ast=None):
        if getter is None and getter_ast is not None:
            getter = _compile_lambda(getter_ast)
        if getter_ast is None:
            getter_ast = _get_ast_lambda(0)
        self._getter = getter
        self.getter_ast = getter_ast

        if setter is True and setter_ast is None:
            setter_ast = _getter_to_setter(getter_ast)
            setter = None
        if setter is not None and setter_ast is None:
            setter_ast = _get_ast_lambda(1)
        if setter_ast is not None and setter is None:
            setter = _compile_lambda(setter_ast)
        self._setter = setter
        self._twoway = setter is not None
        self.setter_ast = setter_ast

    @property
    def twoway(self) -> bool:
        return self._twoway

    def __call__(self, model: M, value: Optional[T] = None) -> T:
        if value is not None:
            # Setter callback
            if not self._setter:
                raise ValueError("Setter callback is not defined for this bind")
            self._setter(model, value)
            return value
        else:
            # Getter callback
            return self._getter(model)

    def map(self, fn: Callable[[T], Any], fn_ast=None) -> 'bind[M, Any]':
        """Map the value of the bind to a new value using the provided function."""
        if not isinstance(self, (list, tuple)):
            fn_ast = _get_ast_lambda(0)
            return bind.map((self,), fn, fn_ast=fn_ast)
        if fn_ast is None:
            fn_ast = _get_ast_lambda(1)
        getters = [x.getter_ast for x in self]
        class Transformer(ast.NodeTransformer):
            def visit_Name(self, node: ast.Name):
                for arg, getter in zip(fn_ast.args.args, getters):
                    if node.id == arg.arg:
                        return getter.body
                return node
        new_getter_ast = Transformer().visit(fn_ast)
        new_getter = _compile_lambda(new_getter_ast)
        return bind(getter=new_getter, getter_ast=new_getter_ast)


Bindable = Union[T, 'bind[Any, T]']
