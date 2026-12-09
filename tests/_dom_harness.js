"use strict";

const vm = require("vm");

function toKebab(s) {
  return s.replace(/[A-Z]/g, c => "-" + c.toLowerCase());
}

function splitTopLevelCommas(sel) {
  const parts = [];
  let cur = "";
  let quote = "";
  let brackets = 0;
  for (const ch of sel) {
    if (quote) {
      cur += ch;
      if (ch === quote) quote = "";
    } else if (ch === '"' || ch === "'") {
      quote = ch;
      cur += ch;
    } else if (ch === "[") {
      brackets += 1;
      cur += ch;
    } else if (ch === "]") {
      brackets = Math.max(0, brackets - 1);
      cur += ch;
    } else if (ch === "," && brackets === 0) {
      if (cur.trim()) parts.push(cur.trim());
      cur = "";
    } else {
      cur += ch;
    }
  }
  if (cur.trim()) parts.push(cur.trim());
  return parts;
}

function splitCompound(part) {
  const tokens = [];
  let rest = part.trim();
  while (rest.length) {
    let m;
    if ((m = rest.match(/^#([A-Za-z0-9_\-]+)/))) {
      tokens.push({ kind: "id", value: m[1] });
      rest = rest.slice(m[0].length);
    } else if ((m = rest.match(/^\.([A-Za-z0-9_\-]+)/))) {
      tokens.push({ kind: "class", value: m[1] });
      rest = rest.slice(m[0].length);
    } else if ((m = rest.match(/^\[([A-Za-z0-9_\-]+)(?:(\^?=)(?:"([^"]*)"|'([^']*)'))?\]/))) {
      tokens.push({ kind: "attr", name: m[1], op: m[2] || "", value: m[3] !== undefined ? m[3] : m[4] });
      rest = rest.slice(m[0].length);
    } else if ((m = rest.match(/^([A-Za-z][A-Za-z0-9\-]*)/))) {
      tokens.push({ kind: "tag", value: m[1].toLowerCase() });
      rest = rest.slice(m[0].length);
    } else {
      throw new Error("Unsupported selector fragment: " + part);
    }
  }
  return tokens;
}

function matchCompound(el, tokens) {
  if (!el || el.nodeType !== 1) return false;
  for (const t of tokens) {
    if (t.kind === "tag" && el.tagName.toLowerCase() !== t.value) return false;
    if (t.kind === "id" && el.id !== t.value) return false;
    if (t.kind === "class") {
      const classes = (el.getAttribute("class") || "").split(/\s+/).filter(Boolean);
      if (!classes.includes(t.value)) return false;
    }
    if (t.kind === "attr") {
      if (!el.hasAttribute(t.name)) return false;
      const actual = el.getAttribute(t.name);
      if (t.op === "=" && actual !== t.value) return false;
      if (t.op === "^=" && !String(actual).startsWith(t.value)) return false;
    }
  }
  return true;
}

function matchSingleSelector(el, selector) {
  const parts = selector.trim().split(/\s+/).map(splitCompound);
  if (!parts.length) return false;
  if (!matchCompound(el, parts[parts.length - 1])) return false;
  let cur = el.parentElement;
  for (let i = parts.length - 2; i >= 0; i--) {
    while (cur && !matchCompound(cur, parts[i])) {
      cur = cur.parentElement;
    }
    if (!cur) return false;
    cur = cur.parentElement;
  }
  return true;
}

function matchSelector(el, selector) {
  return splitTopLevelCommas(selector).some(sel => matchSingleSelector(el, sel));
}

class DomTextNode {
  constructor(text) {
    this.nodeType = 3;
    this.nodeValue = String(text);
    this.parentElement = null;
  }
  get textContent() { return this.nodeValue; }
  cloneNode() { return new DomTextNode(this.nodeValue); }
}

class DomElement {
  constructor(tag, attrs = {}, text = "") {
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this._attrs = { ...attrs };
    this._rawText = text;
    this.children = [];
    this.parentElement = null;
    this._ownerDoc = null;
    this._listeners = new Map();
    this.style = { setProperty() {} };
    this.scrollTop = 0;
    this._value = attrs.value || "";
    this._checked = "checked" in attrs;
    this._readOnly = "readonly" in attrs;

    this.dataset = new Proxy({}, {
      get: (_, prop) => {
        if (typeof prop !== "string") return undefined;
        const attr = "data-" + toKebab(prop);
        return Object.prototype.hasOwnProperty.call(this._attrs, attr) ? this._attrs[attr] : undefined;
      },
      set: (_, prop, val) => {
        const attr = "data-" + toKebab(prop);
        this._attrs[attr] = String(val);
        return true;
      },
      deleteProperty: (_, prop) => {
        const attr = "data-" + toKebab(prop);
        delete this._attrs[attr];
        return true;
      },
    });
  }
  get id() { return this._attrs.id || ""; }
  set id(v) { this._attrs.id = String(v); }
  get className() { return this._attrs.class || ""; }
  set className(v) { this._attrs.class = String(v); }
  get type() { return this._attrs.type || ""; }
  set type(v) { this._attrs.type = String(v); }
  get hidden() { return Object.prototype.hasOwnProperty.call(this._attrs, "hidden"); }
  set hidden(v) {
    if (v) this._attrs.hidden = "";
    else delete this._attrs.hidden;
  }
  get open() { return Object.prototype.hasOwnProperty.call(this._attrs, "open"); }
  set open(v) {
    if (v) this._attrs.open = "";
    else delete this._attrs.open;
  }
  get disabled() { return Object.prototype.hasOwnProperty.call(this._attrs, "disabled"); }
  set disabled(v) {
    if (v) this._attrs.disabled = "";
    else delete this._attrs.disabled;
  }
  get readOnly() { return this._readOnly; }
  set readOnly(v) { this._readOnly = Boolean(v); }
  get value() { return this._value; }
  set value(v) { this._value = String(v); }
  get checked() { return this._checked; }
  set checked(v) { this._checked = Boolean(v); }
  get nextElementSibling() {
    if (!this.parentElement) return null;
    const idx = this.parentElement.children.indexOf(this);
    return idx >= 0 && idx + 1 < this.parentElement.children.length ? this.parentElement.children[idx + 1] : null;
  }
  get childNodes() {
    const out = [];
    if (this._rawText) out.push(new DomTextNode(this._rawText));
    for (const child of this.children) out.push(child);
    return out;
  }
  get textContent() {
    if (!this.children.length) return this._rawText;
    return this._rawText + this.children.map(c => c.textContent).join("");
  }
  set textContent(v) {
    this.children = [];
    this._rawText = String(v);
  }
  hasAttribute(name) { return Object.prototype.hasOwnProperty.call(this._attrs, name); }
  getAttribute(name) { return this.hasAttribute(name) ? this._attrs[name] : null; }
  setAttribute(name, value) { this._attrs[name] = String(value); }
  removeAttribute(name) { delete this._attrs[name]; }
  contains(other) {
    let cur = other;
    while (cur) {
      if (cur === this) return true;
      cur = cur.parentElement;
    }
    return false;
  }
  cloneNode(deep = false) {
    const copy = new DomElement(this.tagName.toLowerCase(), this._attrs, this._rawText);
    copy._ownerDoc = this._ownerDoc;
    if (deep) {
      for (const child of this.children) copy.appendChild(child.cloneNode(true));
    }
    return copy;
  }
  appendChild(child) {
    if (child && child.nodeType === 3) {
      this._rawText += child.nodeValue;
      return child;
    }
    if (child.parentElement) {
      const idx = child.parentElement.children.indexOf(child);
      if (idx >= 0) child.parentElement.children.splice(idx, 1);
    }
    child.parentElement = this;
    if (this._ownerDoc && !child._ownerDoc) child._ownerDoc = this._ownerDoc;
    this.children.push(child);
    return child;
  }
  append(...nodes) {
    for (const n of nodes) this.appendChild(n);
  }
  addEventListener(type, fn) {
    if (!this._listeners.has(type)) this._listeners.set(type, []);
    this._listeners.get(type).push(fn);
  }
  dispatchEvent(type, extra = {}) {
    let cur = this;
    const event = {
      type,
      target: this,
      currentTarget: this,
      defaultPrevented: false,
      preventDefault() { this.defaultPrevented = true; },
      ...extra,
    };
    while (cur) {
      event.currentTarget = cur;
      const list = cur._listeners.get(type) || [];
      for (const fn of list) fn(event);
      cur = cur.parentElement;
    }
    return event;
  }
  click() {
    if (this.disabled) return;
    this.dispatchEvent("click");
  }
  getBoundingClientRect() { return { top: 10, bottom: 100 }; }
  scrollIntoView() {}
  focus() {
    if (this._ownerDoc) this._ownerDoc.activeElement = this;
  }
  select() {}
  matches(sel) { return matchSelector(this, sel); }
  closest(sel) {
    let cur = this;
    while (cur) {
      if (matchSelector(cur, sel)) return cur;
      cur = cur.parentElement;
    }
    return null;
  }
  querySelectorAll(sel) {
    const out = [];
    const visit = node => {
      for (const child of node.children) {
        if (matchSelector(child, sel)) out.push(child);
        visit(child);
      }
    };
    visit(this);
    return out;
  }
  querySelector(sel) {
    return this.querySelectorAll(sel)[0] || null;
  }
}

function buildElement(node) {
  const el = new DomElement(node.tag, node.attrs, node.text || "");
  for (const child of node.children || []) {
    el.appendChild(buildElement(child));
  }
  return el;
}

function runPage(tree, script, storageMap, fn) {
  const store = storageMap || new Map();
  const rootEl = buildElement(tree);
  const htmlEl = rootEl.querySelector("html") || rootEl;
  const bodyEl = rootEl.querySelector("body") || rootEl;
  const docListeners = new Map();
  const winListeners = new Map();
  const activeIntervals = new Map();
  let nextIntervalId = 1;
  let clearIntervalCalls = 0;
  let copiedText = "";
  let printCallMode = null;

  const document = {
    documentElement: htmlEl,
    body: bodyEl,
    activeElement: null,
    getElementById(id) { return rootEl.querySelector("#" + id); },
    querySelector(sel) { return rootEl.querySelector(sel); },
    querySelectorAll(sel) { return rootEl.querySelectorAll(sel); },
    createElement(tag) {
      const el = new DomElement(tag);
      el._ownerDoc = document;
      return el;
    },
    createTextNode(text) { return new DomTextNode(text); },
    addEventListener(type, fn) {
      if (!docListeners.has(type)) docListeners.set(type, []);
      docListeners.get(type).push(fn);
    },
    dispatchDocEvent(type, extra = {}) {
      const ev = {
        type,
        target: extra.target || bodyEl,
        defaultPrevented: false,
        preventDefault() { this.defaultPrevented = true; },
        ...extra,
      };
      for (const fn of docListeners.get(type) || []) fn(ev);
    },
  };
  bodyEl.addEventListener("click", ev => {
    for (const fn of docListeners.get("click") || []) fn(ev);
  });
  (function attachOwnerDoc(node) {
    node._ownerDoc = document;
    for (const child of node.children) attachOwnerDoc(child);
  })(rootEl);

  const windowObj = {
    localStorage: {
      getItem: k => (store.has(k) ? store.get(k) : null),
      setItem: (k, v) => store.set(k, String(v)),
      removeItem: k => store.delete(k),
    },
    matchMedia: () => ({ matches: false, addEventListener() {}, addListener() {} }),
    addEventListener(type, fn) {
      if (!winListeners.has(type)) winListeners.set(type, []);
      winListeners.get(type).push(fn);
    },
    dispatchEvent(type) {
      for (const fn of winListeners.get(type) || []) fn({ type });
    },
    requestAnimationFrame: () => 1,
    innerHeight: 900,
    scrollY: 0,
    scrollTo: () => {},
    history: { replaceState() {} },
    location: { hash: "" },
    setInterval(cb) {
      const id = nextIntervalId++;
      activeIntervals.set(id, cb);
      return id;
    },
    clearInterval(id) {
      clearIntervalCalls += 1;
      activeIntervals.delete(id);
    },
    setTimeout: () => 1,
    print: () => { printCallMode = bodyEl.dataset.printMode || "solutions"; },
  };

  const context = {
    window: windowObj,
    document,
    navigator: {
      clipboard: {
        writeText: txt => {
          copiedText = txt;
          return Promise.resolve();
        },
      },
    },
    CSS: { escape: s => String(s) },
    console,
    Set, Map, Array, Object, String, Number, Boolean, Math, JSON, Promise,
  };
  vm.createContext(context);
  vm.runInContext(script, context);
  return fn({
    document,
    windowObj,
    storageMap: store,
    getCopied: () => copiedText,
    getPrintCallMode: () => printCallMode,
    getClearIntervalCalls: () => clearIntervalCalls,
    tickIntervals(times = 1) {
      for (let i = 0; i < times; i++) {
        for (const cb of [...activeIntervals.values()]) cb();
      }
    },
  });
}

module.exports = { DomElement, buildElement, runPage };
