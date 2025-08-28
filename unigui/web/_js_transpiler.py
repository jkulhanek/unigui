import ast


class WebBuildContext:
    def __init__(self):
        self.functions = {}




def transpile(ctx, node):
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
    return ""
