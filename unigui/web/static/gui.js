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


const model = {
  _callbacks: [],
  onchange: function(callback) {
    this._callbacks.push(callback);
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

function setValue(gui, element, key, value, model) {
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
  } else if (key === "visible") {
    element.classList.toggle("hidden", !value);
  } else if (key.startsWith("on")) {
    // If the value is a RemoteCall, make it remote dispatch
    if (value instanceof RemoteCall) {
      const callback = (...args) => {
        gui.dispatchCallback(value.callback_id);
      };
      element[key] = callback;
    } else {
      element[key] = value;
    }
  } else if (key === "render") {
    const state = element._renderState || {};
    element._renderState = state;

    async function render() {
      try {
        const bbox = element.getBoundingClientRect();
        var bitmap = await gui.remoteCall(value.callback_id, [[bbox.width, bbox.height]], {}, "render_matplotlib_figure");
        bitmap = eval(`(${bitmap})`);
        element.setAttribute("src", bitmap);
        while (state.renderRequested) {
          state.renderRequested = false;
          await render();
        }
      } finally {
        state.renderTask = null;
      }
    }
    if (!element._renderInitialized) {
      const ro = new ResizeObserver(() => {
        if (state.renderTask && !state.renderTask.done) {
          state.renderRequested = true;
        } else {
          state.renderTask = render();
        }
      });
      ro.observe(element, { box: 'border-box' });
    }
    if (state.renderTask && !state.renderTask.done) {
      state.renderRequested = true;
    } else {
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
  }

  dispatchCallback(callback_id) {
    this.connector.send({
      type: "callback",
      callback_id: callback_id,
    });
  }

  async remoteCall(callback_id, args, kwargs, wrapper) {
    return await this.connector.call({
      callback_id: callback_id,
      type: "call",
      args: args,
      kwargs: kwargs,
      wrapper: wrapper,
    });
  }

  setupObserver(element, key, cb) {
    if (key === 'value') {
      element.addEventListener("changing", (event) => {
        cb(event.target.value);
      });
      element.addEventListener("input", (event) => {
        cb(event.target.value);
      });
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

  attachDOM(root) {
    root = root || document;
    // Apply bindings
    [...root.querySelectorAll("[data-bind]")].forEach(element => {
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
        }
        if (binding[key].set) {
          this.setupObserver(element, key, (value) => binding[key].set(model, value));
        }
      }
      model.onchange(() => {
        for (var key in binding) {
          if (!binding[key].get) continue;
          var newValue = binding[key].get(model);
          if (newValue !== oldValues[key]) {
            setValue(gui, element, key, newValue, model);
            oldValues[key] = newValue;
          }
        }
      });
    });

    [...root.querySelectorAll("[data-init]")].forEach(element => {
      var init_str = element.getAttribute("data-init");
      if (!init_str) return;
      var init = eval(`(${init_str})`);
      for (var key in init) {
        const newValue = init[key];
        setValue(gui, element, key, newValue, model);
      }
    });
  }

  start({ initialChanges=null }) {
    this.attachDOM();
    
    if (initialChanges !== null) {
      // Apply initial changes to the model
      model.build(initialChanges);
    }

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
      socket.send(JSON.stringify({
        thread,
        ...message,
      }));
    });
  }

  async run(model) {
    this._trackGC(model);
    model.onchange(async (changes) => {
      if (this._disableOnChange) return;
      await this._ensureSocket();
      this.send({
        type: "update",
        changes: changes,
      });
    });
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
        const headerLength = new DataView(await blob.slice(0, 4).arrayBuffer()).getUint32(0, false);
        message = JSON.parse(await blob.slice(4, 4 + headerLength).text());
        // Read binnary buffers
        if (blob.size > 4 + headerLength) {
          message.payload = blob.slice(4 + headerLength);
        }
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

  _trackGC(model) {
    // Track remote GC
    const gcCount = {};
    model.onchange((changes, oldchanges) => {
      const deletedObjects = [];
      for (const key in changes) {
        if (changes[key] instanceof RemoteCall) {
          const callback_id = changes[key].callback_id;
          if (!gcCount[callback_id]) {
            gcCount[callback_id] = 0;
          }
          gcCount[callback_id]++;
        }
      }
      for (const key in oldchanges) {
        if (oldchanges[key] instanceof RemoteCall) {
          const callback_id = oldchanges[key].callback_id;
          if (gcCount[callback_id]) {
            gcCount[callback_id]--;
            if (gcCount[callback_id] <= 0) {
              delete gcCount[callback_id];
              deletedObjects.push(callback_id);
            }
          }
        }
      }
      if (deletedObjects.length > 0) {
        this.send({
          type: "garbage_collect",
          deleted_ids: deletedObjects,
        });
      }
    });
  }
}

const connector = new WebSocketConnector({ url: "/websocket", clientId: window.clientId });
const gui = new Gui({ connector });
window.gui = gui;
gui.model = model;
