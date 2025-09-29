import builtins
import dataclasses
import ast
import inspect
import copy
from functools import partial
import threading
from typing import Generic, TypeVar, Callable, Union, Any, Optional, Set
from ._utils import make_async_throttled_dispatcher


T = TypeVar('T')
M = TypeVar('M', bound='ViewModel')


class IgnoreUpdate(Exception):
    pass


def get_dependencies(fn_ast):
    model_name = fn_ast.args.args[0].arg
    dependencies = set()
    # Now, detect the dependencies
    for node in ast.walk(fn_ast):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == model_name:
            # This is an attribute access, add it to dependencies
            dependencies.add(node.attr)
    return dependencies


def function_dependencies(dependencies=None, **kwargs):
    def wrap(fn):
        _dependencies = dependencies
        if _dependencies is None:
            # Detect dependencies using ast
            from executing import Source
            frame = inspect.currentframe().f_back
            function_ast = Source.executing(frame).node
            _dependencies = get_dependencies(function_ast)
        else:
            _dependencies = set(dependencies)
        prop = computed_property(lambda _: fn, dependencies=_dependencies, **kwargs)
        prop.has_changed = lambda value, old_value: True
        return prop
    return wrap


class computed_property(Generic[M, T]):
    def __init__(self, 
                 getter: Callable[[M], T]=None, 
                 dependencies: Set[str]=None,
                 asynchronous: bool = False):
        self.getter = getter
        self.dependencies = set(dependencies)
        self.asynchronous = asynchronous
        self._cache = None
        if asynchronous:
            self._dispatcher = make_async_throttled_dispatcher()

    def __new__(cls, getter=None, *, dependencies=None, **kwargs):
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
        del owner
        if instance is None:
            return self
        return self.get(instance)

    def __set__(self, instance: M, value: T):
        raise AttributeError("Cannot set a computed property")

    def has_changed(self, value, old_value):
        return value != old_value

    def get(self, instance: M, name: Optional[str] = None) -> T:
        new_request = tuple((name, getattr(instance, name)) for name in self.dependencies)
        if self._cache is None or new_request != self._cache[0]:
            # If the cache is empty or the dependencies have changed, recompute
            if not self.asynchronous or name is None or self._cache is None:
                try:
                    self._cache = (new_request, self.getter(instance))
                except IgnoreUpdate:
                    if self._cache is None: raise
                output = self._cache[1]
            else:
                output = self._cache[1]

                def _recompute():
                    value = self.getter(instance)
                    self._cache = (new_request, value)
                    if self.has_changed(value, output):
                        instance._notify_update({name: value})
                self._dispatcher(_recompute)
        else:
            output = self._cache[1]
        return output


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
            if isinstance(value, dataclasses.Field):
                if value.default_factory is not dataclasses.MISSING:
                    value = value.default_factory()
                elif value.default is not dataclasses.MISSING:
                    value = copy.deepcopy(value.default)
                else:
                    value = None
            setattr(self, name, value)

    def __setattr__(self, name: str, value: T):
        if name.startswith('_'):
            # Skip private attributes
            object.__setattr__(self, name, value)
            return

        self.update({name: value})

    def onchange(self, callback: Optional[Callable[[M, Set[str]], None]] = None):
        self._callbacks.append(callback)
        return callback

    def remove_onchange(self, callback: Callable[[M, Set[str]], None]):
        self._callbacks.remove(callback)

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
        old_computed_values = {}
        for name, prop in computed_properties:
            try:
                old_computed_values[name] = prop.get(self, name)
            except IgnoreUpdate:
                old_computed_values[name] = None

        old_values = {}
        for key, value in changes.items():
            old_value = getattr(self, key, None)
            old_values[key] = old_value
            object.__setattr__(self, key, value)

        for name, prop in computed_properties:
            if prop.dependencies.intersection(changes.keys()):
                # If any of the dependencies have changed, recompute the property
                try:
                    new_value = prop.get(self, name)
                    if prop.has_changed(new_value, old_computed_values[name]):
                        # If the computed property value has changed, update it
                        old_values[name] = old_computed_values[name]
                        changes[name] = new_value
                except IgnoreUpdate:
                    pass

        self._notify_update(changes)
        return old_values

    def _notify_update(self, changes):
        # Notify all callbacks that the value has changes
        if not hasattr(self, '_callbacks'):
            super().__setattr__('_callbacks', [])
        for callback in self._callbacks:
            callback(self, changes)


class ViewModelProxy(ViewModel):
    def __init__(self, source: ViewModel):
        self._source = source

    def __getattr__(self, name: str) -> Any:
        return getattr(self._source, name)

    def update(self, changes):
        return self._source.update(changes)


def _ast_bind_method_calls(node_ast, class_ast):
    # First we get the calling frame to inspect the function signature
    self_name = node_ast.args.args[0].arg
    print(self_name)
    node_ast = copy.deepcopy(node_ast)
    class Transformer(ast.NodeTransformer):
        def visit_Call(self, node: ast.Name):
            if isinstance(node.ctx, ast.Load) and node.id not in bound_arg_names:
                # Replace 'self' with the first argument of the function
                if node.id in default_bounds:
                    return default_bounds[node.id]
                elif node.id in f_locals:
                    return ast.Constant(f_locals[node.id])
                elif node.id in f_globals:
                    return ast.Constant(f_globals[node.id])
                elif node.id in vars(builtins):
                    return node
                else:
                    raise ValueError(f"Variable '{node.id}' not found in frame locals or globals.")
            elif isinstance(node.ctx, ast.Store) and node.id not in bound_arg_names:
                # This is a variable assignment, we need to add it to the bound arguments
                bound_arg_names.add(node.id)
            return node
    if isinstance(node_ast, ast.Lambda):
        default_bounds = {
            name.arg: Transformer().visit(value) for name, value in zip(node_ast.args.args[-len(node_ast.args.defaults):], node_ast.args.defaults)
        }
        for k in default_bounds:
            bound_arg_names.remove(k)
    node_ast = Transformer().visit(node_ast)
    if isinstance(node_ast, ast.Lambda):
        # Remove arguments with defaults
        node_ast.args = ast.arguments(
            args=[arg for arg in node_ast.args.args if arg.arg in bound_arg_names],
            kwargs={},
            posonlyargs=[],
            kwonlyargs=[],
            kw_defaults=[],
            defaults=[],
        )
    return node_ast


def _ast_simplify_pure(node_ast, f_locals, f_globals):
    # First we get the calling frame to inspect the function signature
    functions = {}
    node_ast = copy.deepcopy(node_ast)
    bound_arg_names = set(arg.arg for arg in node_ast.args.args)
    default_bounds = {}
    class Transformer(ast.NodeTransformer):
        def visit_Call(self, node: ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id not in bound_arg_names:
                # Make function calls inline
                if node.func.id in default_bounds:
                    func = default_bounds[node.func.id]
                elif node.func.id in f_locals:
                    func = f_locals[node.func.id]
                elif node.func.id in f_globals:
                    func = f_globals[node.func.id]
                elif node.func.id in vars(builtins):
                    return node
                else:
                    raise ValueError(f"Function '{node.func.id}' not found in frame locals or globals.")
                if not callable(func):
                    raise ValueError(f"Function '{node.func.id}' is not callable.")
                assert isinstance(func, pure), "Only pure functions can be inlined"
                default_bounds[node.func.id] = ast.Name(id=node.func.id, ctx=ast.Load())
                functions[node.func.id] = func.ast_node
                assert not isinstance(node_ast, ast.Lambda), "Cannot inline functions inside lambdas"
            return super().generic_visit(node)

        def visit_Name(self, node: ast.Name):
            if isinstance(node.ctx, ast.Load) and node.id not in bound_arg_names:
                # Replace 'self' with the first argument of the function
                if node.id in default_bounds:
                    return default_bounds[node.id]
                elif node.id in f_locals:
                    value = f_locals[node.id]
                elif node.id in f_globals:
                    value = f_globals[node.id]
                elif node.id in vars(builtins):
                    return node
                else:
                    raise ValueError(f"Variable '{node.id}' not found in frame locals or globals.")
                return ast.Constant(value)
            elif isinstance(node.ctx, ast.Store) and node.id not in bound_arg_names:
                # This is a variable assignment, we need to add it to the bound arguments
                bound_arg_names.add(node.id)
            return node
    if isinstance(node_ast, ast.Lambda):
        default_bounds = {
            name.arg: Transformer().visit(value) for name, value in zip(node_ast.args.args[-len(node_ast.args.defaults):], node_ast.args.defaults)
        }
        for k in default_bounds:
            bound_arg_names.remove(k)
    node_ast = Transformer().visit(node_ast)
    if isinstance(node_ast, ast.Lambda):
        # Remove arguments with defaults
        node_ast.args = ast.arguments(
            args=[arg for arg in node_ast.args.args if arg.arg in bound_arg_names],
            kwargs={},
            posonlyargs=[],
            kwonlyargs=[],
            kw_defaults=[],
            defaults=[],
        )
    if not isinstance(node_ast, ast.Lambda):
        body = []
        for _, func_ast in functions.items():
            body.append(func_ast)
        body.extend(node_ast.body)
        node_ast.body = body
    return node_ast


def _get_ast_lambda(idx=0):
    # First we get the calling frame to inspect the function signature
    import inspect
    from executing import Source
    frame = inspect.currentframe().f_back.f_back
    ast_node = Source.executing(frame).node
    assert isinstance(ast_node, ast.Call), "Expected a function call"
    lambda_node = ast_node.args[idx]
    # Now we have the getter 
    assert isinstance(lambda_node, ast.Lambda), "Expected a lambda function for the getter callback."
    lambda_node = _ast_simplify_pure(lambda_node, frame.f_locals, frame.f_globals)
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


class pure:
    def __init__(self, callback):
        import inspect
        from executing import Source
        frame = inspect.currentframe().f_back
        parent_frame = frame.f_back
        ast_node = Source.executing(frame).node
        if isinstance(ast_node, ast.FunctionDef):
            ast_node = Source.executing(frame).node
            # This is the case when pure is used as a decorator without parentheses
            assert isinstance(ast_node.decorator_list[-1], ast.Name) and ast_node.decorator_list[-1].id == 'pure', "Expected pure decorator"
            ast_node = copy.copy(ast_node)
            ast_node.decorator_list = []
            ast_node = _ast_simplify_pure(ast_node, frame.f_locals, frame.f_globals)
        else:
            parent_ast_node = Source.executing(parent_frame).node
            if not isinstance(parent_ast_node, ast.Call):
                raise ValueError("Expected a function call")
            ast_node = parent_ast_node.args[0]
            # Now we have the getter 
            assert isinstance(ast_node, ast.Lambda), "Expected a lambda function for the getter callback."
            ast_node = _ast_simplify_pure(ast_node, parent_frame.f_locals, parent_frame.f_globals)
        self.ast_node = ast_node
        self.callback = callback

    def __call__(self, *args, **kwargs):
        return self.callback(*args, **kwargs)


class bind(Generic[M, T]):
    def __init__(self, getter: Callable[[M], T], setter: Callable[[M, T], None] = None, getter_ast=None, setter_ast=None):
        if getter is None and getter_ast is not None:
            getter = _compile_lambda(getter_ast)
        if getter_ast is None:
            getter_ast = _get_ast_lambda(0)
        self._getter = getter
        self.getter_ast = getter_ast
        self.getter_dependencies = set()
        if getter_ast is not None:
            self.getter_dependencies = get_dependencies(getter_ast)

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

    def map(self, fn=None, fn_ast=None) -> 'bind[M, Any]':
        """Map the value of the bind to a new value using the provided function."""
        if not isinstance(self, (list, tuple)):
            if fn_ast is None:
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

    def has_changed(self, model, changes):
        del model
        return any(self.getter_dependencies.intersection(changes.keys()))


Bindable = Union[T, 'bind[Any, T]']
