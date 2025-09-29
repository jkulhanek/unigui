const isNarrowScreen = () => window.innerWidth < 1000;
let menuVisible = !isNarrowScreen();


const rangeInputs = document.querySelectorAll('input[type="range"]')
function handleRangeInputChange(e) {
  const { min, max, value } = e.target;
  let percentage = (1*max > 1*min) ? ((1*value - 1*min) * 100 / (1*max - 1*min)) : 0;
  e.target.style.backgroundSize = percentage + '% 100%'
}
rangeInputs.forEach(input => {
  input.addEventListener('input', handleRangeInputChange);
  input.addEventListener('modelchange', handleRangeInputChange);
});


function makeGLProxy(gl) {
  const ctx = {
    _stack: [],
    _current: [],
  };
  window.gl = gl;
  gl.glClear = gl.clear;
  gl.glClearColor = gl.clearColor;

  function identity() {
    const m = new Float32Array(16);
    m[0]=1; m[5]=1; m[10]=1; m[15]=1;
    return m;
  }

  function clone(m) {
    const c = new Float32Array(16);
    c.set(m);
    return c;
  }

  // function load(m) { this._current.set(m); }

  function glLoadIdentity() { this._current = identity(); }
  gl.glLoadIdentity = glLoadIdentity.bind(ctx);

  function glPushMatrix() { this._stack.push(clone(this._current)); }
  gl.glPushMatrix = glPushMatrix.bind(ctx);

  function glPopMatrix() {
    if (!this._stack.length) throw new Error('MatrixStack underflow');
    this._current = this._stack.pop();
  }
  gl.glPopMatrix = glPopMatrix.bind(ctx);

  function multiply(b) { // current = current * b
    const a = this._current;
    const out = new Float32Array(16);
    for (let i=0;i<4;i++){
      for (let j=0;j<4;j++){
        out[i*4+j] =
          a[i*4+0]*b[0*4+j] +
          a[i*4+1]*b[1*4+j] +
          a[i*4+2]*b[2*4+j] +
          a[i*4+3]*b[3*4+j];
      }
    }
    this._current = out;
  }
  multiply = multiply.bind(ctx);

  function glTranslate(x,y,z) {
    const t = identity();
    t[12]=x; t[13]=y; t[14]=z;
    multiply(t);
  }
  gl.glTranslate = glTranslate.bind(ctx);

  function glScale(x,y,z) {
    const s = identity();
    s[0]=x; s[5]=y; s[10]=z;
    multiply(s);
  }
  gl.glScale = glScale.bind(ctx);

  function glRotate(angle, ax,ay,az) {
    const len = Math.hypot(ax,ay,az) || 1;
    ax/=len; ay/=len; az/=len;
    const c=Math.cos(angle), s=Math.sin(angle), t=1-c;

    const r = new Float32Array(16);
    r[0]=t*ax*ax+c;   r[1]=t*ax*ay+s*az; r[2]=t*ax*az-s*ay; r[3]=0;
    r[4]=t*ax*ay-s*az;r[5]=t*ay*ay+c;   r[6]=t*ay*az+s*ax; r[7]=0;
    r[8]=t*ax*az+s*ay;r[9]=t*ay*az-s*ax;r[10]=t*az*az+c;   r[11]=0;
    r[12]=0; r[13]=0; r[14]=0; r[15]=1;
    multiply(r);
  }
  gl.glRotate = glRotate.bind(ctx);

  gl.glEnable = gl.enable;
  gl.glViewport = gl.viewport;
  gl.glMatrixMode = gl.matrixMode;

  gl.glEnableClientState = gl.enableClientState;
  gl.glDisableClientState = gl.disableClientState;
  gl.glVertexPointer = gl.vertexPointer;
  gl.glColorPointer = gl.colorPointer;
  gl.glDrawElements = gl.drawElements;
  return gl;
}


const model = {
  _callbacks: [],
  onchange: function(callback) {
    this._callbacks.push(callback);
    return callback;
  },
  removeCallback: function(callback) {
    const index = this._callbacks.indexOf(callback);
    if (index < 0) throw Error(`Missing callback ${callback}`)
    this._callbacks.splice(index, 1);
  },
  _setattr: function (name, value) {
    this.update({[name]: value});
  },
  update: function (changes) {
    const oldValues = {};
    for (const key in changes) {
      oldValues[key] = this[key];
      this[`#${key}`] = changes[key];
    }
    for (const callback of this._callbacks) {
      callback(changes, oldValues);
    }
    return oldValues;
  },
  build: function (values) {
    for (const key in values) {
      this[`#${key}`] = values[key];
      Object.defineProperty(this, key, {
        get: () => this[`#${key}`],
        set: (value) => this._setattr(key, value),
      });
    }
    this._callbacks.forEach(callback => {
      callback(values, {});
    });
  },
};

function makeViewModelItemProxy(model, item, itemsBinding, index) {
  const out = {
    ...model,
    onchange: (callback) => {
      const itemCache = { item };
      const newCallback = (changes, oldValues) => {
        if (changes.items && changes.items[index] !== itemCache.item) {
          const oldItem = itemCache.item;
          itemCache.item = changes.items[index];
          callback({ ...changes, item: itemCache.item }, { ...oldValues, item: oldItem });
        }
      }
      return model.onchange(newCallback);
    },
  };
  Object.defineProperty(out, "item", {
    get: () => itemsBinding.get(model)[index],
    set: (value) => {
      const newValue = itemsBinding.get(model).slice();
      newValue.splice(index, 1, value);
      itemsBinding.set(model, newValue);
    }
  });
  return out;
}

function setValue(gui, element, key, value, model, binding) {
  if (key === "value") {
    element.value = value;
  } else if (key === "disabled") {
    element.disabled = value;
  } else if (key === "checked") {
    element.checked = value;
  } else if (key === "html") {
    element.innerHTML = value;
  } else if (key === "options") {
    element.innerHTML = "";
      value.forEach(option => {
      const opt = document.createElement("option");
      opt.value = option;
      opt.textContent = option;
      element.appendChild(opt);
    });
  } else if (key === "items") {
    const templateContainer = element.children[0];
    for (let i = 0; i < value.length; ++i) {
      if (i >= element.children.length-1) {
        // Create new child from template
        const child = templateContainer.cloneNode(true);
        child.classList.remove("repeater-template");
        child.classList.add("repeater-item");
        child.removeAttribute("data-bind-disable");
        element.appendChild(child);
        const { callbacks } = gui.attachDOM(child, makeViewModelItemProxy(model, value[i], binding, i));
        child.attachedCallbacks = callbacks;
        child.setAttribute("data-bind-disable", "true");
      } else if (element.children[i+1].hasAttribute("data-repeater-init")) {
        const child = element.children[i+1];
        child.removeAttribute("data-bind-disable");
        child.removeAttribute("data-repeater-init");
        const { callbacks } = gui.attachDOM(child, makeViewModelItemProxy(model, value[i], binding, i));
        child.attachedCallbacks = callbacks;
        child.setAttribute("data-bind-disable", "true");
      }
    }
    for (let i = value.length+1; i < element.children.length; ++i) {
      // Remove extra children
      const child = element.children[i];
      element.removeChild(child);
      for (const cb of child.attachedCallbacks) {
        model.removeCallback(cb);
      }
    }
  } else if (key === "visible") {
    element.classList.toggle("hidden", !value);
  } else if (key.startsWith("on")) {
    // If the value is a RemoteCall, make it remote dispatch
    if (value instanceof RemoteCall) {
      const callback = (...args) => {
        // TODO: add current model view
        gui.dispatchCallback(value.callback_id);
      };
      element[key] = callback;
    } else {
      element[key] = () => value(model);
    }
  } else if (key === "render_Viewport3D") {
    let state = element._renderState;
    if (!state) {
      const gl = element.getContext("webgl");
      state = element._renderState = {};
      state.renderFn = value;
      state.ctx = {
        gl: makeGLProxy(gl),
        register_vbo: (name, dtype, data) => {
        },
        register_array: (name, dtype, data) => {
        },
      };
    }
    state.renderFn(model, state.ctx);
  } else if (key === "render") {
    const state = element._renderState || {};
    state.callback_id = value.callback_id;
    element._renderState = state;
    async function render() {
      const currentTask = [...state.nextTask];
      state.nextTask = null;
      try {
        const bbox = element.getBoundingClientRect();
        const [callback_id, width, height] = currentTask;
        var bitmap = await gui.remoteCall(state.callback_id, [[width, height]], {}, "render_matplotlib_figure");
        // Set Blob as image source
        const blob = new Blob([bitmap.data], { type: bitmap.mime });
        const url = URL.createObjectURL(blob);
        element.setAttribute("src", url);
        // Revoke the object URL after the image has loaded
        // to avoid memory leaks
        element.onload = () => {
          URL.revokeObjectURL(url);
        };
        while (state.nextTask && (state.nextTask[0] !== currentTask[0] || state.nextTask[1] !== currentTask[1] || state.nextTask[2] !== currentTask[2])) {
          await render();
        }
      } finally {
        state.renderTask = null;
      }
    }
    if (!element._renderInitialized) {
      const ro = new ResizeObserver((e) => {
        const width = Math.round(e[0].contentRect.width);
        const height = Math.round(e[0].contentRect.height);
        state.nextTask = [value.callback_id, width, height];
        if (!state.renderTask || state.renderTask.done) {
          state.renderTask = render();
        }
      });
      ro.observe(element, { box: 'border-box' });
    }
    const bbox = element.getBoundingClientRect();
    state.nextTask = [value.callback_id, bbox.width, bbox.height];
    if (!state.renderTask || state.renderTask.done) {
      state.renderTask = render();
    }
  } else {
    element.setAttribute(key, value);
  }
  element.dispatchEvent(new Event("modelchange"));
}

class RemoteCall {
  constructor(callback_id) {
    this.callback_id = callback_id;
  }
}

class Gui {
  constructor({ connector }) {
    this.connector = connector;
    this.dispatchCallback = this.dispatchCallback.bind(this);
    this.remoteCall = this.remoteCall.bind(this);
  }

  async dispatchCallback(callback_id) {
    try {
      this.connector.gcIncrement(callback_id);
      await this.connector.send({
        type: "callback",
        callback_id: callback_id,
      });
    } finally {
      this.connector.gcDecrement(callback_id);
    }
  }

  async remoteCall(callback_id, args, kwargs, wrapper) {
    try {
      this.connector.gcIncrement(callback_id);
      return await this.connector.call({
        callback_id: callback_id,
        type: "call",
        args: args,
        kwargs: kwargs,
        wrapper: wrapper,
      });
    } finally {
      this.connector.gcDecrement(callback_id);
    }
  }

  setupObserver(element, key, cb) {
    if (key === 'value') {
      const updateCb = (event) => {
        let value = event.target.value;
        if (event.target.type === "range") {
          value = 1 * value;
        }
        cb(value);
      }
      element.addEventListener("changing", updateCb);
      element.addEventListener("input", updateCb);
    } else if (key === 'size') {
      var oldbb = {width: -1, height: -1};
      const ro = new ResizeObserver((entries) => {
        for (const e of entries) {
          const { inlineSize: width, blockSize: height } = e.borderBoxSize[0];
          if (width !== oldbb.width || height !== oldbb.height) {
            oldbb = { width, height };
            cb([Math.round(width), Math.round(height)]);
          } 
        }
      });
      ro.observe(element, { box: 'border-box' });
    } else if (key === 'checked') {
      element.addEventListener("change", (event) => {
        cb(event.target.checked);
      });
    }
  }

  attachDOM(root, model) {
    // Apply bindings
    const callbacks = [];
    [...root.querySelectorAll("[data-bind]")].forEach(element => {
      // Exclude all elements with data-bind-disable as a parent
      if (element.closest("[data-bind-disable]")) return;
      var binding_str = element.getAttribute("data-bind");
      if (!binding_str) return;
      var binding = eval(`(${binding_str})`);
      var oldValues = {};
      for (var key in binding) {
        if (!binding[key].get && !binding[key].set) {
          binding[key] = {get: binding[key]};
        }
        if (binding[key].get) {
          oldValues[key] = binding[key].get(model);
          setValue(gui, element, key, oldValues[key], model, binding[key]);
        }
        if (binding[key].set) {
          this.setupObserver(element, key, (value) => binding[key].set(model, value));
        }
      }
      const updateDOM = () => {
        for (var key in binding) {
          if (!binding[key].get) continue;
          var newValue = binding[key].get(model);
          if (newValue !== oldValues[key]) {
            setValue(gui, element, key, newValue, model, binding[key]);
            oldValues[key] = newValue;
          }
        }
      }
      callbacks.push(model.onchange(updateDOM));
    });

    [...root.querySelectorAll("[data-init]")].forEach(element => {
      // Exclude all elements with .repeater-template as a parent
      if (element.closest(".repeater-template")) return;
      var init_str = element.getAttribute("data-init");
      if (!init_str) return;
      var init = eval(`(${init_str})`);
      for (var key in init) {
        const newValue = init[key];
        setValue(gui, element, key, newValue, model);
      }
    });
    return {
      callbacks
    };
  }

  start({ initialChanges=null }) {
    if (initialChanges !== null) {
      // Apply initial changes to the model
      model.build(initialChanges);
    }

    this.attachDOM(document, model);
    this.connector.start(model);
  }
}


class WebSocketConnector {
  constructor({ url, clientId }) {
    this.url = url;
    this.clientId = clientId;
    this._disableOnChange = false;
    this._subscriptions = {};
    this._thread_counter = 0;

    this._toDelete = new Set();
    this._gcCount = {};
  }

  _on_message(message) {
    const { type, ...data } = message;
    if (type === "update") {
      try {
        this._disableOnChange = true;
        const changes_string = data.changes;
        const changes = eval(`(${data.changes})`);
        model.update(changes);
      } finally {
        this._disableOnChange = false;
      }
    } else if (type === "call_response") {
      const { thread, status, error, result, traceback } = data;
      if (this._subscriptions[thread]) {
        const [resolve, reject] = this._subscriptions[thread];
        delete this._subscriptions[thread];
        if (status === "success") {
          resolve(result);
        } else {
          console.error("Error in remote call:", error, traceback);
          reject({ thread, error });
        }
      } else {
        console.error("Received response for unknown thread:", thread);
      }
    } else {
      console.log("Unknown message type:", type);
    }
  }

  async send(message) {
    const socket = await this._ensureSocket();
    socket.send(JSON.stringify(message));
  }

  async call({ ...message }) {
    const socket = await this._ensureSocket();
    const thread = this._thread_counter;
    this._thread_counter++;
    return await new Promise((resolve, reject) => {
      this._subscriptions[thread] = [resolve, reject];
      message = {
        thread,
        ...message,
        ...this.getToDeleteMessage(),
      };
      socket.send(JSON.stringify(message));
    });
  }

  getToDeleteMessage() {
    if (this._toDelete.size > 0) {
      const toDelete = this._toDelete;
      this._toDelete = new Set();
      return { deleted_ids: [...toDelete] };
    }
    return {};
  }

  async run(model) {
    model.onchange(async (changes) => {
      if (this._disableOnChange) return;
      await this._ensureSocket();
      this.send({
        type: "update",
        changes: changes,
        ...this.getToDeleteMessage(),
      });
    });
    this._trackGC(model);
  }

  start(model) {
    this._task = this.run(model);
  }

  _ensureSocket() {
    if (this._socketPromise === undefined) {
      this._socketPromise = this._buildSocket();
    }
    return this._socketPromise;
  }

  async _buildSocket() {
    const socket = await new Promise((resolve, reject) => {
      try {
        const onopen = () => {
          socket.removeEventListener("open", onopen);
          socket.removeEventListener("close", onclose);
          socket.removeEventListener("error", onclose);
          console.log("WebSocket connection established");
          resolve(socket);
        };
        const onclose = (e) => {
          console.log("WebSocket connection closed");
          socket.removeEventListener("open", onopen);
          socket.removeEventListener("close", onclose);
          socket.removeEventListener("error", onclose);
          reject(new Error("WebSocket connection closed"));
        };
        const socket = new WebSocket(this.url);
        socket.binaryType = "blob";
        socket.addEventListener("open", onopen);
        socket.addEventListener("close", onclose);
        socket.addEventListener("error", onclose);
      } catch (error) {
        reject(error);
      }
    });
    const closeAll = (message) => {
      const sub = this._subscriptions;
      this._subscriptions = {};
      for (const [thread, [resolve, reject]] of Object.entries(sub)) {
        reject({
          thread,
          status: "error",
          error: message,
        });
      }
    }
    socket.addEventListener("close", () => {
      console.log("WebSocket connection closed");
      this._socketPromise = undefined;
      closeAll("WebSocket connection closed");
    });
    socket.addEventListener("error", (error) => {
      console.error("WebSocket error:", error);
      closeAll("WebSocket error");
    });
    socket.addEventListener("message", async (event) => {
      let message;
      if (event.data instanceof Blob) {
        const blob = event.data;
        const numBuffers = new DataView(await blob.slice(0, 4).arrayBuffer()).getUint32(0, false);
        const bufferSizesData = new DataView(await blob.slice(4, 4 + 4 * numBuffers).arrayBuffer());
        let offset = 4 + 4 * numBuffers;
        const buffers = [];
        for (let i = 0; i < numBuffers; i++) {
          const bufferSize = bufferSizesData.getUint32(i * 4, false);
          const buffer = await blob.slice(offset, offset + bufferSize);
          offset += bufferSize;
          buffers.push(buffer);
        }
        message = JSON.parse(await buffers[0].text());
        // Fill in the buffers
        const fillBuffers = (obj) => {
          if (obj && typeof obj === 'object') {
            for (const key in obj) {
              if (obj[key] && typeof obj[key] === 'object' && obj[key].__buffer__ !== undefined) {
                const index = obj[key].__buffer__;
                obj[key] = buffers[index+1];
              } else {
                fillBuffers(obj[key]);
              }
            }
          }
        };
        fillBuffers(message);
      } else {
        message = JSON.parse(event.data);
      }
      this._on_message(message);
    });
    socket.send(JSON.stringify({
      "client_id": this.clientId
    }));
    return socket;
  }

  gcIncrement(callback_id) {
    this._toDelete.delete(callback_id);
    if (!this._gcCount[callback_id]) {
      this._gcCount[callback_id] = 0;
    }
    this._gcCount[callback_id]++;
  }

  gcDecrement(callback_id) {
    if (this._gcCount[callback_id]) {
      this._gcCount[callback_id]--;
      if (this._gcCount[callback_id] <= 0) {
        delete this._gcCount[callback_id];
        this._toDelete.add(callback_id);
      }
    }
  }

  _trackGC(model) {
    // Track remote GC
    this._gcCount = {};
    model.onchange((changes, oldchanges) => {
      const deletedObjects = [];
      for (const key in changes) {
        if (changes[key] instanceof RemoteCall) {
          const callback_id = changes[key].callback_id;
          this.gcIncrement(callback_id);
        }
      }
      for (const key in oldchanges) {
        if (oldchanges[key] instanceof RemoteCall) {
          const callback_id = oldchanges[key].callback_id;
          this.gcDecrement(callback_id);
        }
      }
    });
  }
}

const connector = new WebSocketConnector({ url: "/websocket", clientId: window.clientId });
const gui = new Gui({ connector });
window.gui = gui;
gui.model = model;
