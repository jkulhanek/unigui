const isNarrowScreen = () => window.innerWidth < 1000;
let menuVisible = !isNarrowScreen();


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
      callback(changes);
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
    for (const callback of this._callbacks) {
      callback(values);
    }
  },
};
window.model = model;

function setValue(element, key, value) {
  if (key === "value") {
    element.value = value;
  } else if (key === "disabled") {
    element.disabled = value;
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
  } else if (key === "onclick") {
    element.onclick = value;
  } else {
    element.setAttribute(key, value);
  }
}

function setupObserver(element, key, cb) {
  if (key === 'value') {
    element.addEventListener("changing", (event) => {
      cb(event.target.value);
    });
    element.addEventListener("input", (event) => {
      cb(event.target.value);
    });
  } else if (key === 'checked') {
    element.addEventListener("change", (event) => {
      cb(event.target.checked);
    });
  }
}

// Apply bindings
[...document.querySelectorAll("[data-bind]")].forEach(element => {
  var binding_str = element.getAttribute("data-bind");
  if (!binding_str) return;
  var binding = eval("("+binding_str+")");
  var oldValues = {};
  for (var key in binding) {
    if (!binding[key].get) {
      binding[key] = {get: binding[key]};
    }
    oldValues[key] = binding[key].get(model);
    if (binding[key].set) {
      setupObserver(element, key, (value) => binding[key].set(model, value));
    }
  }
  model.onchange(() => {
    for (var key in binding) {
      var newValue = binding[key].get(model);
      if (newValue !== oldValues[key]) {
        setValue(element, key, newValue);
        oldValues[key] = newValue;
      }
    }
  });
});


class WebSocketConnector {
  constructor({ url }) {
    this.url = url;
    this._socket = undefined;
    this._disableOnChange = false;
  }

  _on_message(message) {
    const { type, ...data } = message;
    if (type === "update") {
      try {
        this._disableOnChange = true;
        model.update(data.changes);
      } finally {
        this._disableOnChange = false;
      }
    } else {
      console.log("Unknown message type:", type);
    }
  }

  async run(model) {
    await this._ensure_socket();
    model.onchange(async (changes) => {
      if (this._disableOnChange) return;
      this._ensure_socket();
      const message = {
        type: "update",
        changes: changes,
      };
      this._socket.send(JSON.stringify(message));
    });
  }

  start(model) {
    this._task = this.run(model);
  }

  async _ensure_socket() {
    if (this._socket === undefined) {
      this._socket = await new Promise((resolve, reject) => {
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
      this._socket.addEventListener("close", () => {
        console.log("WebSocket connection closed");
        this._socket = undefined;
        closeAll("WebSocket connection closed");
      });
      this._socket.addEventListener("error", (error) => {
        console.error("WebSocket error:", error);
        closeAll("WebSocket error");
      });
      this._socket.addEventListener("message", async (event) => {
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
    }
  }
}



class HTTPConnector {
  constructor({ url }) {
    this.url = url;
  }

  start(model) {
    model.onchange(async (changes) => {
      const response = await fetch(`${this.url}/send`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          "type": "update",
          "changes": changes
        }),
      });

      if (!response.ok) {
        let errorMessage = "Connection to HTTP renderer failed";
        try {
          const error = await response.json();
          errorMessage = error.message;
        } catch (e) {}
        // throw new Error(errorMessage);
        // TODO
        console.error(errorMessage);
      }
    });
  }

  async render(params, { flipY = false } = {}) {
    if (!params.output_type) return;
    const response = await fetch(`${this.url}`,{
      method: "POST",  // Disable caching
      cache: "no-cache",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(params),
    });

    if (!response.ok) {
      let errorMessage = "Connection to HTTP renderer failed";
      try {
        const error = await response.json();
        errorMessage = error.message;
      } catch (e) {}
      throw new Error(errorMessage);
    }

    // Read response as blob
    const blob = await response.blob();
    return await createImageBitmap(blob, { imageOrientation: flipY ? "flipY" : undefined });
  }
}

const connector = new WebSocketConnector({ url: "/websocket" });
connector.start(model);
