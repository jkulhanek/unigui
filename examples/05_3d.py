import numpy as np
import copy
import argparse
from contextlib import ExitStack
import sys, os
sys.path.append(os.path.dirname(os.path.dirname(__file__)))
from unigui._viewmodel import ViewModel, bind, function_dependencies, pure
from unigui import _components as components
from unigui._components import ControlPanel, Field, Slider, TextBox, HorizontalStack
from unigui import _components as components


@pure
def build_program(gl, vertex_shader, fragment_shader):
    vertex_shader_id = gl.glCreateShader(gl.GL_VERTEX_SHADER)
    fragment_shader_id = gl.glCreateShader(gl.GL_FRAGMENT_SHADER)
    program_id = gl.glCreateProgram()

    gl.glShaderSource(vertex_shader_id, vertex_shader)
    gl.glCompileShader(vertex_shader_id)

    # Check for compile errors
    result = gl.glGetShaderiv(vertex_shader_id, gl.GL_COMPILE_STATUS)
    if not result:
        raise RuntimeError(gl.glGetShaderInfoLog(vertex_shader_id))

    gl.glShaderSource(fragment_shader_id, fragment_shader)
    gl.glCompileShader(fragment_shader_id)

    result = gl.glGetShaderiv(fragment_shader_id, gl.GL_COMPILE_STATUS)
    if not result:
        raise RuntimeError(gl.glGetShaderInfoLog(fragment_shader_id))

    gl.glAttachShader(program_id, vertex_shader_id)
    gl.glAttachShader(program_id, fragment_shader_id)
    gl.glLinkProgram(program_id)

    # Check for compile errors
    if not gl.glGetProgramiv(program_id, gl.GL_LINK_STATUS):
        log = gl.glGetProgramInfoLog(program_id)
        raise RuntimeError(log)

    gl.glDeleteShader(vertex_shader_id)
    gl.glDeleteShader(fragment_shader_id)
    return program_id


vertex_shader = """
#version 330 core
layout(location = 0) in vec3 position;
layout(location = 1) in vec3 color;
out vec3 fragColor;
uniform mat4 model;
uniform mat4 view;
uniform mat4 projection;
void main()
{
    fragColor = color;
    gl_Position = projection * view * model * vec4(position, 1.0);
}
"""

fragment_shader = """
#version 330 core
in vec3 fragColor;
out vec4 finalColor;
void main()
{
    finalColor = vec4(fragColor, 1.0);
}
"""


class CustomVM(ViewModel):
    rotation_x: int = 30
    rotation_y: int = 30
    rotation_z: int = 0

    @function_dependencies()
    @pure
    def render(self, ctx):
        gl = ctx.gl

        if not ctx.initialized:
            gl.glEnable(gl.GL_DEPTH_TEST)
            gl.glDepthFunc(gl.GL_LESS)
            ctx.program_id = build_program(gl, vertex_shader, fragment_shader)
            ctx.matrix_id = gl.glGetUniformLocation(ctx.program_id, "model")
            ctx.view_id = gl.glGetUniformLocation(ctx.program_id, "view")
            ctx.projection_id = gl.glGetUniformLocation(ctx.program_id, "projection")

            ctx.vertVBO = gl.glGenBuffers(1)
            gl.glBindBuffer(gl.GL_ARRAY_BUFFER, ctx.vertVBO)
            vertices = np.array([
                0.0, 0.0, 0.0,
                 1.0, 0.0, 0.0,
                 1.0, 1.0, 0.0,
                 0.0, 1.0, 0.0,
                 0.0, 0.0, 1.0,
                 1.0, 0.0, 1.0,
                 1.0, 1.0, 1.0,
                 0.0, 1.0, 1.0], dtype=np.float32)
            gl.glBufferData(gl.GL_ARRAY_BUFFER, len(vertices) * 4, vertices, gl.GL_STATIC_DRAW)

            ctx.colorVBO = gl.glGenBuffers(1)
            gl.glBindBuffer(gl.GL_ARRAY_BUFFER, ctx.colorVBO)
            colors = np.array([
                0.0, 0.0, 0.0,
                 1.0, 0.0, 0.0,
                 1.0, 1.0, 0.0,
                 0.0, 1.0, 0.0,
                 0.0, 0.0, 1.0,
                 1.0, 0.0, 1.0,
                 1.0, 1.0, 1.0,
                 0.0, 1.0, 1.0], dtype=np.float32)
            gl.glBufferData(gl.GL_ARRAY_BUFFER, len(colors) * 4, colors, gl.GL_STATIC_DRAW)

            ctx.cubeIdxArray = gl.glGenBuffers(1)
            faces = np.array([
                0, 1, 2, 3,
                 3, 2, 6, 7,
                 1, 0, 4, 5,
                 2, 1, 5, 6,
                 0, 3, 7, 4,
                 7, 6, 5, 4 ], dtype=np.uint32)
            gl.glBindBuffer(gl.GL_ELEMENT_ARRAY_BUFFER, ctx.cubeIdxArray)
            gl.glBufferData(gl.GL_ELEMENT_ARRAY_BUFFER, len(faces) * 4, faces, gl.GL_STATIC_DRAW)

        if ctx.size_changed:
            width, height = ctx.size

            w = max(int(width), 1)
            h = max(int(height), 1)

            gl.glViewport(0, 0, w, h)

            # Fixed-function path (requires Compatibility context!)
            # gl.glMatrixMode(gl.GL_PROJECTION)
            # gl.glLoadIdentity()
            # aspect = float(w) / float(h)
            # GLU.gluPerspective(45.0, aspect, 1.0, 100.0)
            # gl.glMatrixMode(gl.GL_MODELVIEW)


        gl.glClear(gl.GL_COLOR_BUFFER_BIT | gl.GL_DEPTH_BUFFER_BIT)



        # gl.glPushMatrix()    # push the current matrix to the current stack
        # gl.glTranslate(0.0, 0.0, -50.0)    # third, translate cube to specified depth
        # gl.glScale(20.0, 20.0, 20.0)       # second, scale cube
        # gl.glRotate(self.rotation_x, 1.0, 0.0, 0.0)
        # gl.glRotate(self.rotation_y, 0.0, 1.0, 0.0)
        # gl.glRotate(self.rotation_z, 0.0, 0.0, 1.0)
        # gl.glTranslate(-0.5, -0.5, -0.5)   # first, translate cube center to origin

        # gl.glEnableClientState(gl.GL_VERTEX_ARRAY)
        # gl.glEnableClientState(gl.GL_COLOR_ARRAY)

        # gl.glVertexPointer(3, gl.GL_FLOAT, 0, ctx.vertVBO)
        # gl.glColorPointer(3, gl.GL_FLOAT, 0, ctx.colorVBO)

        # gl.glDrawElements(gl.GL_QUADS, len(ctx.cubeIdxArray), gl.GL_UNSIGNED_INT, ctx.cubeIdxArray)

        # gl.glDisableClientState(gl.GL_VERTEX_ARRAY)
        # gl.glDisableClientState(gl.GL_COLOR_ARRAY)

        # gl.glPopMatrix()    # restore the previous modelview matrix
        


def main():
    parser = argparse.ArgumentParser(description="Unigui Example")
    parser.add_argument("--backend", choices=["viser", "qt", "web"], default="web")
    args = parser.parse_args()

    model = CustomVM()
    spec = HorizontalStack([
        components.Viewport3D(
            render=bind(lambda x: x.render),
        ),
        ControlPanel(children=[
            Field(
                label="Rotation X",
                input=Slider(
                    min=0,
                    max=360,
                    value=bind(lambda x: x.rotation_x, True),
                ),
            ),
            Field(
                label="Rotation Y",
                input=Slider(
                    min=0,
                    max=360,
                    value=bind(lambda x: x.rotation_y, True),
                ),
            ),
            Field(
                label="Rotation Z",
                input=Slider(
                    min=0,
                    max=360,
                    value=bind(lambda x: x.rotation_z, True),
                ),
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

