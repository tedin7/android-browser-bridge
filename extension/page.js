/* Resident fixed-operation engine. No remotely supplied scripts or expressions. */
(() => {
  if (globalThis.__browserBridgePageVersion === "1.0.6") return;
  if (globalThis.__browserBridgePageListener) browser.runtime.onMessage.removeListener(globalThis.__browserBridgePageListener);
  const engineVersion = "1.0.6";
  globalThis.__browserBridgePageVersion = engineVersion;
  const epoch = Math.random().toString(36).slice(2, 6);
  let nextRef = 0;
  const identities = new WeakMap(), references = new Map();
  const pageOps = new Set(["read", "inspect", "locate", "click", "double_click", "hover", "focus", "fill", "type", "clear", "select", "check", "press", "scroll", "wait", "click_point", "drag", "webmcp_discover", "webmcp_invoke", "page_batch"]);
  const NON_SHADOW_TAGS = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "SVG", "PATH", "IMG", "BR", "HR", "META", "LINK", "A", "INPUT", "BUTTON", "OPTION", "TEXTAREA", "SELECT", "LABEL"]);
  const SENSITIVE_AUTOCOMPLETE = /(?:^|\s)(?:cc-number|cc-csc|cc-exp|one-time-code)(?:\s|$)/i;
  function getShadowRootFast(el) {
    if (!el || (NON_SHADOW_TAGS.has(el.tagName) && !el.shadowRoot)) return null;
    return "openOrClosedShadowRoot" in el ? el.openOrClosedShadowRoot : el.shadowRoot;
  }
  function resolveAriaElements(el, propName, attrName) {
    const reflected = el?.[propName];
    if (Array.isArray(reflected) && reflected.length) return reflected.filter(Boolean);
    const raw = el?.getAttribute?.(attrName);
    if (!raw) return [];
    const root = el.getRootNode?.() || document;
    const out = [];
    for (const id of raw.trim().split(/\s+/).filter(Boolean)) {
      const target = root.getElementById?.(id) || document.getElementById?.(id);
      if (target) out.push(target);
    }
    return out;
  }
  function fail(code, message) { const error = Error(message); error.code = code; throw error; }
  function reference(el, observedName, knownRole) {
    let ref = identities.get(el);
    if (!ref) { ref = epoch + "-e" + ++nextRef; identities.set(el, ref); }
    if (!references.has(ref) || observedName !== undefined) references.set(ref, {node: new WeakRef(el), role: knownRole !== undefined ? knownRole : roleOf(el), type: el.type, name: observedName});
    if (references.size > 4096) references.delete(references.keys().next().value);
    return ref;
  }
  function normalized(value) { return String(value || "").replace(/\s+/g, " ").trim(); }
  function roleOf(el) {
    const explicit = el.getAttribute("role");
    if (explicit) return explicit.trim().split(/\s+/)[0];
    const tag = el.tagName.toLowerCase(), type = el.type;
    if (tag === "button" || (tag === "input" && ["button", "submit", "reset", "image"].includes(type))) return "button";
    if (tag === "a" && el.hasAttribute("href")) return "link";
    if (tag === "textarea") return "textbox";
    if (tag === "input") return ({checkbox: "checkbox", radio: "radio", range: "slider", number: "spinbutton", search: "searchbox"})[type] || (!["hidden", "file", "color"].includes(type) ? "textbox" : null);
    if (tag === "select") return el.multiple || el.size > 1 ? "listbox" : "combobox";
    if (tag === "option") return "option";
    if (/^h[1-6]$/.test(tag)) return "heading";
    return ({img: "img", summary: "button", progress: "progressbar", meter: "meter", table: "table", tr: "row", td: "cell", th: "columnheader", dialog: "dialog"})[tag] || (el.isContentEditable ? "textbox" : null);
  }
  function labelOf(el) { return normalized(el.labels ? [...el.labels].map(label => label.textContent).join(" ") : ""); }
  function accessibleName(el) {
    const labelledEls = resolveAriaElements(el, "ariaLabelledByElements", "aria-labelledby");
    if (labelledEls.length) {
      const text = normalized(labelledEls.map(node => node.textContent || "").join(" "));
      if (text) return text;
    }
    const aria = el.getAttribute("aria-label");
    if (aria) return normalized(aria);
    const label = labelOf(el); if (label) return label;
    if (el.tagName === "IMG" || el.type === "image") return normalized(el.getAttribute("alt") || el.title);
    if (el.tagName === "INPUT" && ["button", "submit", "reset"].includes(el.type)) return normalized(el.value || (el.type === "submit" ? "Submit" : el.type === "reset" ? "Reset" : ""));
    return normalized(el.innerText || el.textContent || el.title || el.getAttribute("placeholder"));
  }
  function allElements(root = document) {
    const result = [], roots = [root];
    for (let i = 0; i < roots.length; i++) {
      for (const el of roots[i].querySelectorAll("*")) {
        result.push(el);
        const sr = getShadowRootFast(el);
        if (sr) roots.push(sr);
      }
    }
    return result;
  }
  function semanticArgs(args) { return ["role", "name", "label", "testId", "textQuery"].some(key => typeof args[key] === "string") || typeof args.text === "string"; }
  function find(args) {
    let elements;
    if (args.ref) {
      const previous = references.get(args.ref);
      const el = previous?.node.deref();
      if (!el || !el.isConnected) fail("STALE_REFERENCE", "Element reference is stale; read or locate the page again");
      if (roleOf(el) !== previous.role || el.type !== previous.type || (previous.name !== undefined && accessibleName(el).slice(0, 180) !== previous.name)) fail("STALE_REFERENCE", "Observed target semantics changed; locate and confirm the current control again");
      elements = [el];
    } else if (typeof args.selector === "string" && args.selector.trim()) {
      const parts = args.selector.split(/\s*>>>\s*/);
      let roots = [document];
      try {
        for (let i = 0; i < parts.length; i++) {
          elements = roots.flatMap(root => [...root.querySelectorAll(parts[i])]);
          if (i < parts.length - 1) roots = elements.map(getShadowRootFast).filter(Boolean);
        }
      } catch (_) { fail("INVALID_SELECTOR", "Invalid CSS selector"); }
    } else if (semanticArgs(args)) elements = allElements();
    else fail("INVALID_SELECTOR", "Provide selector, ref, role, name, label, testId or textQuery");
    if (!semanticArgs(args)) return elements;
    const match = (actual, requested) => typeof requested !== "string" || (args.exact === false ? normalized(actual).toLocaleLowerCase().includes(normalized(requested).toLocaleLowerCase()) : normalized(actual) === normalized(requested));
    const text = args.textQuery ?? (typeof args.text === "string" ? args.text : undefined);
    elements = elements.filter(el => (!args.name || roleOf(el) || el.hasAttribute("aria-label") || el.hasAttribute("aria-labelledby") || el.labels?.length) && match(roleOf(el), args.role) && match(accessibleName(el), args.name) && match(labelOf(el), args.label) && match(el.getAttribute("data-testid") || el.getAttribute("data-test-id") || el.getAttribute("data-test"), args.testId) && match(el.innerText || el.textContent, text));
    // Text-only queries select the deepest matching node rather than every containing ancestor.
    if (typeof text === "string" && !args.role && !args.name && !args.label && !args.testId && !args.selector && !args.ref) {
      const matches = new Set(elements);
      const ancestors = new Set();
      for (const el of elements) for (let parent = el.parentElement || el.getRootNode().host; parent; parent = parent.parentElement || parent.getRootNode().host) if (matches.has(parent)) ancestors.add(parent);
      elements = elements.filter(el => !ancestors.has(el));
      elements = [...new Set(elements.map(el => el.closest("button,a[href],[role=button],[role=link],summary") || el))];
    }
    return args.includeHidden ? elements : elements.filter(visible);
  }
  function one(args) {
    const matches = find(args);
    if (!matches.length) fail("NOT_FOUND", "No element matches; use wait or read first");
    if (matches.length !== 1) fail("NOT_UNIQUE", `Selector must match one element; matched ${matches.length}`);
    return matches[0];
  }
  function visible(el, measuredRect = null) {
    if (!el?.isConnected) return false;
    const style = getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden" || style.visibility === "collapse") return false;
    if (typeof el.checkVisibility === "function" && style.display !== "contents") {
      if (!el.checkVisibility({checkOpacity: false, checkVisibilityCSS: true})) return false;
    }
    const rect = measuredRect && typeof measuredRect === "object" ? measuredRect : el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }
  function enabled(el) {
    if (el.disabled === true || el.getAttribute("aria-disabled") === "true") return false;
    return !el.matches?.(":disabled");
  }
  function actionable(el, args, editing = false) {
    if (!el.isConnected) fail("STALE_REFERENCE", "Element detached from document");
    if (!enabled(el)) fail("DISABLED", "Element is disabled");
    if (editing && el.readOnly) fail("READ_ONLY", "Element is read-only");
    if (!args.force && !visible(el)) fail("NOT_VISIBLE", "Element is not visible");
    if (typeof el.scrollIntoView === "function") {
      const rect = el.getBoundingClientRect?.();
      if (rect && rect.width > 0 && rect.height > 0) {
        const bounds = viewportBounds();
        if (rect.bottom <= bounds.top || rect.top >= bounds.bottom || rect.right <= bounds.left || rect.left >= bounds.right) {
          el.scrollIntoView({block: "center", inline: "nearest", behavior: "instant"});
        }
      }
    }
  }
  function selectorFor(element, siblingCache) {
    const root = element.getRootNode(), parts = [];
    for (let el = element; el && el.nodeType === 1; el = el.parentElement) {
      if (el.id && root.querySelectorAll("#" + CSS.escape(el.id)).length === 1) {
        parts.unshift("#" + CSS.escape(el.id)); break;
      }
      let suffix = "";
      if (el.parentElement) {
        let entries = siblingCache.get(el.parentElement);
        if (!entries) {
          entries = new Map(); const counts = new Map();
          for (const child of el.parentElement.children) {
            const count = (counts.get(child.tagName) || 0) + 1; counts.set(child.tagName, count);
            entries.set(child, count);
          }
          siblingCache.set(el.parentElement, entries);
        }
        suffix = `:nth-of-type(${entries.get(el)})`;
      }
      parts.unshift(el.tagName.toLowerCase() + suffix);
    }
    const own = parts.join(" > ");
    return root.host ? selectorFor(root.host, siblingCache) + " >>> " + own : own;
  }
  const descriptorFields = new Set(["ref", "tag", "role", "accessibleName", "text", "visible", "enabled", "rect", "selector", "type", "name", "href", "checked", "options"]);
  function selectedResponseFields(args) {
    if (args.responseFields === undefined) return null;
    if (!Array.isArray(args.responseFields) || args.responseFields.length > descriptorFields.size || args.responseFields.some(field => typeof field !== "string" || !descriptorFields.has(field))) fail("INVALID_ARGUMENT", "responseFields must contain known element descriptor fields");
    return new Set(args.responseFields);
  }
  function compactOptions(optionEls, isAria = false, isDatalist = false) {
    const options = [...optionEls];
    const list = options.slice(0, 25).map(option => {
      if (!isAria) {
        const rawVal = (typeof option.value === "string" && option.value) ? option.value : (option.getAttribute?.("value") ?? "");
        const text = normalized(option.text || option.textContent || option.innerText || rawVal).slice(0, 80);
        const value = isDatalist && rawVal === "" && text ? text : (option.value ?? rawVal ?? text);
        return text === value && !option.disabled && !option.selected ? value : {value, ...(text !== value ? {text} : {}), ...(option.selected ? {selected: true} : {}), ...(option.disabled ? {disabled: true} : {})};
      }
      const text = normalized(option.innerText || option.textContent || "").slice(0, 80);
      const value = option.getAttribute?.("data-value") ?? option.getAttribute?.("value") ?? text;
      const selected = option.getAttribute?.("aria-selected") === "true";
      const disabled = option.getAttribute?.("aria-disabled") === "true";
      return text === value && !disabled && !selected ? value : {value, ...(text !== value ? {text} : {}), ...(selected ? {selected: true} : {}), ...(disabled ? {disabled: true} : {})};
    });
    return {options: list, truncated: options.length > 25};
  }
  function comboboxOptions(el) {
    for (const [prop, attr] of [["ariaControlsElements", "aria-controls"], ["ariaOwnsElements", "aria-owns"]]) {
      for (const controlled of resolveAriaElements(el, prop, attr)) {
        const found = controlled.querySelectorAll?.('[role="option"]') || [];
        if (found.length) return found;
      }
    }
    return [];
  }
  function portalComboboxOptions(el) {
    const portalSelectors = ['[role="listbox"]', '.cdk-overlay-container [role="option"]', '[data-radix-popper-content-wrapper] [role="option"]', '.MuiPopper-root [role="option"]', '.ant-select-dropdown [role="option"]'];
    const roots = [document];
    const seen = new Set(), options = [];
    const collect = node => {
      if (!node || seen.has(node)) return;
      if (node.getAttribute?.("role") === "option") { seen.add(node); options.push(node); return; }
      for (const opt of node.querySelectorAll?.('[role="option"]') || []) {
        if (!seen.has(opt)) { seen.add(opt); options.push(opt); }
      }
    };
    for (const root of roots) {
      for (const sel of [...portalSelectors, '[popover]:popover-open']) {
        try {
          for (const match of root.querySelectorAll?.(sel) || []) {
            if (visible(match)) collect(match);
          }
        } catch (_) {}
      }
    }
    return options;
  }
  function describe(el, cache = new WeakMap(), selectors = true, fields = null, consumedListboxes = null, precomputed = null) {
    const wants = field => fields === null || fields.has(field);
    const hasPrecomputed = precomputed && typeof precomputed === "object";
    const rect = hasPrecomputed ? precomputed.rect : el.getBoundingClientRect();
    const observedName = wants("accessibleName") ? accessibleName(el).slice(0, 180) : undefined;
    const role = (hasPrecomputed && precomputed.role !== undefined) ? precomputed.role : roleOf(el);
    const isVisible = hasPrecomputed ? precomputed.visible : visible(el, rect);
    const result = {ref: reference(el, observedName, role), tag: el.tagName.toLowerCase(), role, visible: isVisible, enabled: enabled(el)};
    if (wants("accessibleName")) result.accessibleName = observedName;
    if (wants("text")) {
      const label = el.getAttribute("aria-label") || (el.labels ? [...el.labels].map(label => label.textContent).join(" ") : "");
      result.text = (label || el.innerText || "").trim().slice(0, 180);
    }
    if (wants("rect")) result.rect = {x: Math.round(rect.x), y: Math.round(rect.y), width: Math.round(rect.width), height: Math.round(rect.height)};
    if (selectors && wants("selector")) result.selector = selectorFor(el, cache);
    if (wants("type") && el.type) result.type = el.type;
    if (wants("name") && el.name) result.name = el.name;
    if (wants("href") && el.href) result.href = el.getAttribute("href");
    if (wants("checked")) {
      if (el.hasAttribute?.("aria-checked")) result.checked = el.getAttribute("aria-checked") === "true";
      else if (el.tagName === "INPUT" && (el.type === "checkbox" || el.type === "radio")) result.checked = Boolean(el.checked);
    }
    // Select, combobox/listbox, and datalist options travel with the control (requested via type or options) so agents need no extra inspect turn.
    if (wants("type") || (fields !== null && fields.has("options"))) {
      const docRoot = el.getRootNode?.() || document;
      if (el.tagName === "SELECT" && el.options) {
        const {options, truncated} = compactOptions(el.options, false);
        result.options = options;
        if (truncated) result.optionsTruncated = true;
      } else if (role === "combobox" || role === "listbox") {
        let optionEls = [];
        if (role === "listbox") {
          if (!consumedListboxes?.has(el)) optionEls = el.querySelectorAll?.('[role="option"]') || [];
        } else {
          optionEls = comboboxOptions(el);
          if (!optionEls.length && el.getAttribute?.("aria-expanded") === "true") {
            optionEls = portalComboboxOptions(el);
          }
        }
        if (optionEls.length) {
          const {options, truncated} = compactOptions(optionEls, true);
          result.options = options;
          if (truncated) result.optionsTruncated = true;
        } else if (role === "combobox" && el.getAttribute?.("aria-expanded") === "false" && el.getAttribute?.("aria-haspopup") === "listbox") {
          result.optionsLazy = true;
        }
      } else if (el.tagName === "INPUT" && el.getAttribute?.("list")) {
        const listEl = docRoot.getElementById?.(el.getAttribute("list")) || document.getElementById?.(el.getAttribute("list"));
        const optionEls = listEl?.querySelectorAll?.("option") || [];
        if (optionEls.length) {
          const {options, truncated} = compactOptions(optionEls, false, true);
          result.options = options;
          if (truncated) result.optionsTruncated = true;
        }
      }
    }
    return result;
  }
  function viewportInfo() {
    const visual = window.visualViewport;
    return {width: innerWidth, height: innerHeight, documentWidth: document.documentElement.getBoundingClientRect().width, visibility: document.visibilityState,
      visual: visual ? {width: visual.width, height: visual.height, offsetLeft: visual.offsetLeft, offsetTop: visual.offsetTop, scale: visual.scale} : null};
  }
  function layoutInfo(el) {
    const style = getComputedStyle(el), rect = el.getBoundingClientRect(), visual = window.visualViewport;
    const left = visual?.offsetLeft || 0, top = visual?.offsetTop || 0;
    const right = left + (visual?.width ?? innerWidth), bottom = top + (visual?.height ?? innerHeight);
    const rendered = visible(el), x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
    const inViewport = rendered && rect.right > left && rect.bottom > top && rect.left < right && rect.top < bottom;
    const centerInViewport = rendered && x >= left && y >= top && x < right && y < bottom;
    const hit = centerInViewport ? hitAt({clientX: x, clientY: y}) : null;
    const hitTest = !!hit && composedContains(el, hit);
    return {
      position: style.position, top: style.top, right: style.right, bottom: style.bottom, left: style.left,
      zIndex: style.zIndex, display: style.display, overflowX: style.overflowX, overflowY: style.overflowY,
      clientWidth: el.clientWidth, clientHeight: el.clientHeight, scrollWidth: el.scrollWidth, scrollHeight: el.scrollHeight,
      inViewport, centerInViewport, hitTest, hitTestPerformed: centerInViewport, occluded: hit ? !hitTest : null
    };
  }
  function position(target) {
    const windowTarget = target === window, element = document.scrollingElement;
    return {x: windowTarget ? scrollX : target.scrollLeft, y: windowTarget ? scrollY : target.scrollTop,
      maxX: Math.max(0, (windowTarget ? element.scrollWidth - innerWidth : target.scrollWidth - target.clientWidth)),
      maxY: Math.max(0, (windowTarget ? element.scrollHeight - innerHeight : target.scrollHeight - target.clientHeight))};
  }
  function setText(el, value, inputType = "insertText") {
    const event = new InputEvent("beforeinput", {bubbles: true, cancelable: true, composed: true, inputType, data: value});
    if (!el.dispatchEvent(event)) fail("CANCELED", "Page canceled the input action");
    if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) {
      const prevValue = el.value;
      const proto = el instanceof HTMLInputElement ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype;
      Object.getOwnPropertyDescriptor(proto, "value").set.call(el, value);
      if (el.value !== value) fail("INVALID_VALUE", "Browser rejected this value for the input type");
      try {
        const unwrapped = el.wrappedJSObject || el;
        if (unwrapped?._valueTracker && typeof unwrapped._valueTracker.setValue === "function") {
          unwrapped._valueTracker.setValue(prevValue);
        }
      } catch (_) {}
    } else if (el.isContentEditable) el.textContent = value;
    else fail("NOT_EDITABLE", "Use input, textarea, or contenteditable");
    el.dispatchEvent(new InputEvent("input", {bubbles: true, composed: true, inputType, data: value}));
  }
  function editableText(el) {
    if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) return el.value;
    if (el.isContentEditable) return el.textContent;
    fail("NOT_EDITABLE", "Element does not support text editing");
  }
  function insertText(el, text, inputType = "insertText") {
    if (el.isContentEditable) {
      const selection = el.getRootNode().getSelection?.() || window.getSelection();
      let range = selection?.rangeCount ? selection.getRangeAt(0) : null;
      if (!range || !el.contains(range.commonAncestorContainer)) { range = document.createRange(); range.selectNodeContents(el); range.collapse(false); }
      if (!el.dispatchEvent(new InputEvent("beforeinput", {bubbles: true, cancelable: true, composed: true, inputType, data: text}))) fail("CANCELED", "Page canceled the input action");
      range.deleteContents(); const node = document.createTextNode(text); range.insertNode(node); range.setStartAfter(node); range.collapse(true);
      selection?.removeAllRanges(); selection?.addRange(range);
      el.dispatchEvent(new InputEvent("input", {bubbles: true, composed: true, inputType, data: text})); return;
    }
    const value = editableText(el), start = el.selectionStart ?? value.length, end = el.selectionEnd ?? value.length;
    setText(el, value.slice(0, start) + text + value.slice(end), inputType);
    if (typeof el.setSelectionRange === "function" && el.selectionStart !== null) el.setSelectionRange(start + text.length, start + text.length);
  }
  function viewportBounds() {
    const visual = window.visualViewport;
    const width = visual?.width ?? innerWidth, height = visual?.height ?? innerHeight;
    if (!(width > 0 && height > 0 && document.documentElement.getBoundingClientRect().width > 0)) fail("VIEWPORT_UNAVAILABLE", "This page has no rendered viewport; open Firefox and select this tab in its UI, then check read.viewport before retrying");
    return {left: visual?.offsetLeft || 0, top: visual?.offsetTop || 0, right: (visual?.offsetLeft || 0) + width, bottom: (visual?.offsetTop || 0) + height};
  }
  function renderFrame() {
    if (typeof requestAnimationFrame !== "function") return Promise.resolve();
    return new Promise(resolve => {
      let frame, timer;
      const finish = () => { clearTimeout(timer); if (frame) cancelAnimationFrame(frame); resolve(); };
      frame = requestAnimationFrame(finish); timer = setTimeout(finish, 120);
    });
  }
  async function pointer(el, args) {
    actionable(el, args);
    let bounds = viewportBounds(), rect = el.getBoundingClientRect();
    const outside = rect.left < bounds.left || rect.top < bounds.top || rect.right > bounds.right || rect.bottom > bounds.bottom;
    if (outside) {
      const beforeX = scrollX, beforeY = scrollY, beforeRect = rect;
      el.scrollIntoView({block: "center", inline: "nearest", behavior: "instant"});
      rect = el.getBoundingClientRect();
      if (beforeX !== scrollX || beforeY !== scrollY || beforeRect.left !== rect.left || beforeRect.top !== rect.top) await renderFrame();
      actionable(el, args); bounds = viewportBounds(); rect = el.getBoundingClientRect();
    }
    let point, hit;
    const hasHitTest = typeof document.elementFromPoint === "function";
    for (let attempt = 0; attempt < 2; attempt++) {
      const left = Math.max(bounds.left, rect.left), top = Math.max(bounds.top, rect.top);
      const right = Math.min(bounds.right, rect.right), bottom = Math.min(bounds.bottom, rect.bottom);
      if (right <= left || bottom <= top) fail("NOT_VISIBLE", "Element does not intersect the rendered viewport");
      point = {clientX: (left + right) / 2, clientY: (top + bottom) / 2, bubbles: true, cancelable: true, view: window};
      if (!hasHitTest) return point;
      hit = hitAt(point);
      if (hit || args.force || attempt === 1) break;
      await renderFrame(); bounds = viewportBounds(); rect = el.getBoundingClientRect();
    }
    if (!args.force && (!hit || !composedContains(el, hit))) fail("COVERED", hit ? "Element is covered by another element" : "The browser could not verify an actionable element at this point; bring Firefox and this tab to the foreground");
    return point;
  }
  async function mouseClick(el, args, detail) {
    const point = await pointer(el, args);
    if (typeof PointerEvent === "function") el.dispatchEvent(new PointerEvent("pointerdown", {...point, pointerType: "mouse", pointerId: 1, buttons: 1}));
    const proceed = el.dispatchEvent(new MouseEvent("mousedown", {...point, buttons: 1, detail}));
    if (proceed) el.focus({preventScroll: true});
    if (typeof PointerEvent === "function") el.dispatchEvent(new PointerEvent("pointerup", {...point, pointerType: "mouse", pointerId: 1}));
    el.dispatchEvent(new MouseEvent("mouseup", {...point, detail}));
    // HTMLElement.click applies native checkbox/radio defaults; event dispatch alone does not.
    if (typeof el.click === "function") el.click();
    else el.dispatchEvent(new MouseEvent("click", {...point, detail}));
    return point;
  }
  function viewportPoint(x, y) {
    const bounds = viewportBounds();
    if (typeof x !== "number" || typeof y !== "number" || !Number.isFinite(x) || !Number.isFinite(y) || x < bounds.left || y < bounds.top || x >= bounds.right || y >= bounds.bottom) fail("INVALID_ARGUMENT", "Coordinates must be finite viewport CSS pixels within the visible page");
    return {clientX: x, clientY: y, bubbles: true, cancelable: true, view: window};
  }
  function hitAt(point) {
    if (typeof document.elementFromPoint !== "function") return null;
    let el = document.elementFromPoint(point.clientX, point.clientY);
    while (el) {
      const sr = getShadowRootFast(el);
      if (!sr?.elementFromPoint) break;
      const inner = sr.elementFromPoint(point.clientX, point.clientY);
      if (!inner || inner === el) break;
      el = inner;
    }
    return el;
  }
  function composedContains(ancestor, child) {
    for (let node = child; node; node = node.parentElement || node.getRootNode().host) if (node === ancestor) return true;
    return false;
  }
  function dispatchPointer(el, name, point, buttons = 0) {
    if (typeof PointerEvent !== "function") return true;
    return el.dispatchEvent(new PointerEvent(name, {...point, pointerType: "mouse", pointerId: 1, isPrimary: true, buttons, button: 0}));
  }
  function inputDuration(args) {
    const duration = args.durationMs ?? 0;
    if (!Number.isInteger(duration) || duration < 0 || duration > 5000) fail("INVALID_ARGUMENT", "durationMs must be an integer from 0 to 5000");
    return duration;
  }
  function inputLifetime() {
    let canceled = false, wake = null;
    const cancel = () => { canceled = true; wake?.(); };
    const visibility = () => { if (document.visibilityState === "hidden") cancel(); };
    addEventListener("pagehide", cancel);
    document.addEventListener("visibilitychange", visibility);
    const check = () => {
      if (canceled || document.visibilityState === "hidden") {
        const error = Error("Input interrupted because the document was hidden or left; release was dispatched. Observe before retrying.");
        error.code = "INPUT_CANCELED"; error.actionMayHaveOccurred = true; throw error;
      }
    };
    return {
      async wait(ms) {
        check();
        if (ms > 0) await new Promise(resolve => {
          let timer;
          wake = () => { clearTimeout(timer); resolve(); };
          timer = setTimeout(wake, ms);
        });
        wake = null; check();
      },
      close() { removeEventListener("pagehide", cancel); document.removeEventListener("visibilitychange", visibility); }
    };
  }
  async function coordinateAction(op, args) {
    const start = viewportPoint(args.x, args.y), hit = hitAt(start);
    if (!hit) fail("NOT_FOUND", "No page element at these coordinates");
    const el = args.selector || args.ref || semanticArgs(args) ? one(args) : hit;
    actionable(el, args);
    if (!args.force && !composedContains(el, hit)) fail("COVERED", "The requested element is not at these coordinates");
    const target = hit;
    for (let parent = target; parent; parent = parent.parentElement || parent.getRootNode().host) if (!enabled(parent)) fail("DISABLED", "Element or its containing control is disabled");
    let end, steps;
    const duration = op === "drag" ? inputDuration(args) : 0;
    if (op === "drag") {
      end = viewportPoint(args.toX, args.toY); steps = args.dragSteps ?? args.steps ?? 10;
      if (!Number.isInteger(steps) || steps < 1 || steps > 60) fail("INVALID_ARGUMENT", "Drag steps must be an integer from 1 to 60");
    }
    dispatchPointer(target, "pointermove", start);
    target.dispatchEvent(new MouseEvent("mousemove", start));
    const lifetime = op === "drag" ? inputLifetime() : null;
    let releasePoint = start;
    try {
    const down = dispatchPointer(target, "pointerdown", start, 1);
    const mouseDown = target.dispatchEvent(new MouseEvent("mousedown", {...start, buttons: 1, detail: 1}));
    if (down && mouseDown) target.focus?.({preventScroll: true});
    if (op === "click_point") {
      dispatchPointer(target, "pointerup", start);
      target.dispatchEvent(new MouseEvent("mouseup", {...start, detail: 1}));
      // Dispatching click preserves point coordinates and browser activation behavior.
      target.dispatchEvent(new MouseEvent("click", {...start, detail: 1}));
      return {ok: true, ref: reference(target), x: start.clientX, y: start.clientY, trustedEvents: false};
    }
    const started = performance.now();
    for (let i = 1; i <= steps; i++) {
      await lifetime.wait(Math.max(0, started + duration * i / steps - performance.now()));
      const point = {...start, clientX: start.clientX + (end.clientX - start.clientX) * i / steps, clientY: start.clientY + (end.clientY - start.clientY) * i / steps};
      releasePoint = point;
      dispatchPointer(target, "pointermove", point, 1);
      target.dispatchEvent(new MouseEvent("mousemove", {...point, buttons: 1}));
    }
    // Native range widgets do not apply untrusted pointer defaults; update their fixed value explicitly.
    if (target instanceof HTMLInputElement && target.type === "range" && down && mouseDown) {
      const rect = target.getBoundingClientRect(), style = getComputedStyle(target);
      const vertical = style.writingMode.startsWith("vertical"), min = Number(target.min || 0), max = Number(target.max || 100);
      let ratio = vertical ? (end.clientY - rect.y) / rect.height : (end.clientX - rect.x) / rect.width;
      if (style.direction === "rtl") ratio = 1 - ratio;
      let value = min + Math.max(0, Math.min(1, ratio)) * (max - min);
      const step = target.step === "any" ? 0 : Number(target.step || 1);
      if (step > 0) value = min + Math.round((value - min) / step) * step;
      value = Number(Math.max(min, Math.min(max, value)).toPrecision(12));
      setText(target, String(value), "insertReplacementText");
      target.dispatchEvent(new Event("change", {bubbles: true, composed: true}));
    }
    return {ok: true, ref: reference(target), from: {x: start.clientX, y: start.clientY}, to: {x: end.clientX, y: end.clientY}, steps, durationMs: duration, trustedEvents: false};
    } finally {
      if (lifetime) {
        try { dispatchPointer(target, "pointerup", releasePoint); }
        finally { try { target.dispatchEvent(new MouseEvent("mouseup", {...releasePoint, detail: 1})); } finally { lifetime.close(); } }
      }
    }
  }
  // Observable evidence after synthetic input; never a claim about application semantics.
  const stateAttributes = ["aria-expanded", "aria-checked", "aria-selected", "aria-pressed", "aria-activedescendant", "open"];
  const noChangeHint = "No observable DOM change; canvas or delayed application effects may still have occurred. Verify application state before repeating. If synthetic input was ignored, use a native companion device (args.package) for a real tap if available.";
  function targetState(el) {
    const parts = [];
    for (let node = el, depth = 0; node?.nodeType === 1 && depth < 4; node = node.parentElement, depth++)
      for (const name of stateAttributes) if (node.hasAttribute(name)) parts.push(depth + name + "=" + node.getAttribute(name));
    if (typeof el.checked === "boolean") parts.push("checked=" + el.checked);
    if ("value" in el && typeof el.value === "string") parts.push("value=" + el.value);
    return parts.join("|");
  }
  // Apps rewrite their own URL encoding (%3A -> :) without navigating.
  function sameUrl(a, b) { try { return decodeURIComponent(a) === decodeURIComponent(b); } catch (_) { return a === b; } }
  function linked(a, b) { return composedContains(a, b) || composedContains(b, a); }
  function waitForDomSettle(waitOpt, timeoutMs, targetEl = null) {
    const now = () => (typeof performance !== "undefined" ? performance.now() : Date.now());
    const quietMs = typeof waitOpt === "number" ? Math.min(2000, Math.max(50, waitOpt)) : 80;
    const maxMs = Math.min(5000, Math.max(quietMs + 100, Number(timeoutMs ?? 3000)));
    const started = now();
    if (typeof MutationObserver !== "function") {
      return Promise.resolve({stable: document.readyState === "complete", waitedMs: 0, mutations: 0, readyState: document.readyState});
    }
    return new Promise(resolve => {
      let finished = false, mutations = 0, quietTimer, maxTimer, rafId;
      const styleThrottle = new WeakMap();
      const hasEvents = typeof addEventListener === "function" && typeof removeEventListener === "function";
      function cleanup() {
        observer.disconnect();
        clearTimeout(quietTimer);
        clearTimeout(maxTimer);
        if (rafId && typeof cancelAnimationFrame === "function") cancelAnimationFrame(rafId);
        if (hasEvents) {
          removeEventListener("pagehide", onLeave);
          removeEventListener("beforeunload", onLeave);
          document.removeEventListener?.("readystatechange", onReadyState);
        }
      }
      function finish(stable, extra) {
        if (finished) return;
        finished = true;
        cleanup();
        resolve({stable, waitedMs: Math.round(now() - started), mutations, readyState: document.readyState, ...extra});
      }
      function onLeave() { finish(false, {navigating: true}); }
      function checkQuiet() {
        if (finished) return;
        if (document.readyState === "complete" || now() - started >= maxMs) {
          if (typeof requestAnimationFrame === "function") {
            rafId = requestAnimationFrame(() => {
              if (finished) return;
              rafId = requestAnimationFrame(() => finish(document.readyState === "complete"));
            });
          } else finish(document.readyState === "complete");
        }
      }
      function bump() {
        clearTimeout(quietTimer);
        quietTimer = setTimeout(checkQuiet, quietMs);
      }
      function onReadyState() {
        if (document.readyState === "complete") bump();
      }
      const observer = new MutationObserver(records => {
        let significant = false;
        const t = now();
        for (const rec of records) {
          if (rec.type === "attributes") {
            if (targetEl && rec.target === targetEl && (rec.attributeName === "class" || rec.attributeName === "style")) continue;
            if (rec.oldValue !== null && rec.target?.getAttribute?.(rec.attributeName) === rec.oldValue) continue;
            if (rec.attributeName === "style" || rec.attributeName === "class") {
              const last = styleThrottle.get(rec.target) || 0;
              if (t - last < 200) continue;
              styleThrottle.set(rec.target, t);
            }
          } else if (rec.type === "characterData") {
            if (rec.oldValue !== null && rec.target?.nodeValue === rec.oldValue) continue;
          }
          significant = true;
          break;
        }
        if (significant) { mutations++; bump(); }
      });
      observer.observe(document, {subtree: true, childList: true, attributes: true, attributeOldValue: true, characterData: true, characterDataOldValue: true});
      if (hasEvents) {
        addEventListener("pagehide", onLeave);
        addEventListener("beforeunload", onLeave);
        document.addEventListener?.("readystatechange", onReadyState);
      }
      maxTimer = setTimeout(() => finish(false), maxMs);
      bump();
    });
  }
  async function observeEffect(el, action) {
    if (typeof MutationObserver !== "function" || typeof addEventListener !== "function") return action();
    const url = location.href, state = targetState(el);
    let changes = 0, leaving = false, wake = null;
    // The control's own focus, hover and ripple styling is not an effect of the action.
    const count = records => { for (const record of records) if (!(record.type === "attributes" && ["class", "style"].includes(record.attributeName) && (record.target === el || linked(el, record.target)))) changes++; };
    const observer = new MutationObserver(count);
    const leave = () => { leaving = true; wake?.(); };
    observer.observe(document, {subtree: true, childList: true, attributes: true, characterData: true});
    addEventListener("pagehide", leave); addEventListener("beforeunload", leave);
    try {
      const result = await action();
      const settle = delay => new Promise(resolve => { wake = resolve; if (leaving) resolve(); else setTimeout(resolve, delay); });
      await renderFrame(); count(observer.takeRecords());
      // Menus and dialogs often open after a short timer; wait a little longer only when nothing changed yet.
      if (!leaving && !changes && sameUrl(location.href, url) && targetState(el) === state) { await settle(200); count(observer.takeRecords()); }
      const effect = leaving || !sameUrl(location.href, url) ? "navigation" : !el.isConnected || targetState(el) !== state ? "target_state_changed" : changes ? "dom_changed" : "no_visible_change";
      return {...result, verified: effect !== "no_visible_change", effect, ...(effect === "no_visible_change" ? {hint: noChangeHint} : {})};
    } finally {
      observer.disconnect(); removeEventListener("pagehide", leave); removeEventListener("beforeunload", leave);
    }
  }
  function scrollable(node) {
    if (!(node instanceof Element) || (node.scrollHeight <= node.clientHeight + 1 && node.scrollWidth <= node.clientWidth + 1)) return false;
    const style = getComputedStyle(node);
    return /(auto|scroll|overlay)/.test(style.overflowY + " " + style.overflowX);
  }
  function scrollContainer(el) {
    for (let node = el.parentElement || el.getRootNode().host; node && node !== document.body && node !== document.documentElement; node = node.parentElement || node.getRootNode().host)
      if (scrollable(node)) return node;
    return window;
  }
  // App shells (e.g. Search Console) keep the window fixed and scroll one large inner element.
  function mainScroller() {
    const root = position(window);
    if (root.maxY > 0 || root.maxX > 0) return window;
    let best = window, area = 0;
    for (const el of allElements()) {
      if (el.clientHeight * el.clientWidth <= area || !scrollable(el) || !visible(el)) continue;
      best = el; area = el.clientHeight * el.clientWidth;
    }
    return best;
  }
  async function execute(op, args = {}) {
    if (!pageOps.has(op)) fail("UNSUPPORTED_OPERATION", "Unsupported page operation");
    if (args.expectedDocumentId !== undefined && args.expectedDocumentId !== epoch) fail("STALE_REFERENCE", "Document changed; observe the current page before acting");
    if (op === "page_batch") {
      const steps = Array.isArray(args.steps) ? args.steps : [];
      const results = [], startUrl = location.href;
      for (let index = 0; index < steps.length; index++) {
        const step = steps[index];
        try {
          const result = await execute(step.op, step.args || {});
          results.push({op: step.op, result});
        } catch (error) {
          return {results, completed: results.length, error: {index, code: error.code || "ACTION_ERROR", message: error.message}};
        }
        if (index < steps.length - 1) {
          if (!sameUrl(location.href, startUrl)) {
            return {results, completed: results.length, error: {index: index + 1, code: "STALE_REFERENCE", message: "Page URL changed during batch; observe before continuing"}};
          }
          if (step.op === "click" && step.args?.waitForSettle && !results[results.length - 1]?.result?.pageSettle) {
            await waitForDomSettle(step.args.waitForSettle, step.args.timeoutMs);
          }
          if (["fill", "type", "clear", "check", "select"].includes(step.op)) {
            await Promise.resolve();
            if (typeof requestAnimationFrame === "function") await renderFrame();
          }
        }
      }
      return {results, completed: results.length};
    }
    const responseFields = op === "read" || op === "locate" ? selectedResponseFields(args) : null;
    if (op === "webmcp_discover" || op === "webmcp_invoke") {
      if (typeof createWebMCPAdapter !== "function" || typeof normalizeWebMCPSettings !== "function") fail("WEBMCP_ADAPTER_MISSING", "Reload this tab to load the fixed WebMCP adapter");
      const stored = await browser.storage.local.get(["webmcp"]);
      const adapter = createWebMCPAdapter(document, window, {...normalizeWebMCPSettings(stored.webmcp), beforeInvoke: async toolName => {
        const latest = normalizeWebMCPSettings((await browser.storage.local.get(["webmcp"])).webmcp);
        if (!latest.enabled || !latest.allowedOrigins.includes(document.location.origin) || !latest.allowedToolNames.includes(toolName)) fail("WEBMCP_DISABLED", "WebMCP permission was removed before invocation");
      }});
      const capability = adapter.probe();
      if (op === "webmcp_discover" && !capability.supported) return {capability, tools: [], documentId: epoch, fallback: "DOM"};
      const result = op === "webmcp_discover" ? await adapter.discover() : await adapter.invoke({name: args.toolName, input: args.input, expectedSchema: args.expectedSchema, timeoutMs: args.timeoutMs});
      return {...result, documentId: epoch};
    }
    if (op === "click_point") { const start = viewportPoint(args.x, args.y), hit = hitAt(start); return hit ? observeEffect(hit, () => coordinateAction(op, args)) : coordinateAction(op, args); }
    if (op === "drag") return coordinateAction(op, args);
    if (op === "wait") {
      if (args.state === "settled") return await waitForDomSettle(args.waitForSettle ?? true, args.timeoutMs);
      const timeout = Math.min(15000, Math.max(0, Number(args.timeoutMs ?? 5000))), state = args.state || "visible";
      if (!["visible", "hidden", "attached", "detached"].includes(state)) fail("INVALID_ARGUMENT", "Unknown wait state");
      return await new Promise((resolve, reject) => {
        let observer, timer, interval;
        function finish(error, result) { observer?.disconnect(); clearTimeout(timer); clearInterval(interval); error ? reject(error) : resolve(result); }
        function check() {
          try {
            const matches = find({...args, includeHidden: true}), shown = matches.filter(visible);
            const ready = state === "attached" ? matches.length > 0 : state === "detached" ? matches.length === 0 : state === "visible" ? shown.length > 0 : shown.length === 0;
            if (ready) finish(null, {state, count: matches.length, element: matches[0] ? describe(matches[0]) : null});
          } catch (error) { finish(error); }
        }
        observer = new MutationObserver(check); observer.observe(document, {subtree: true, childList: true, attributes: true});
        timer = setTimeout(() => finish(Object.assign(Error("Element wait timed out"), {code: "TIMEOUT"})), timeout);
        interval = setInterval(check, 100); check();
      });
    }
    if (op === "read") {
      const root = args.selector || args.ref || semanticArgs(args) ? one(args) : document.body;
      if (!root) return {url: location.href, title: document.title, readyState: document.readyState, text: "", elements: [], scroll: position(window), viewport: viewportInfo()};
      const limit = Math.min(100000, Math.max(0, Number(args.textLimit ?? 12000))), max = Math.min(500, Math.max(0, Number(args.maxElements ?? 120)));
      const offset = Math.max(0, Number(args.offset || 0)), textOffset = Math.max(0, Number(args.textOffset || 0)), cache = new WeakMap();
      const rawText = args.text === false ? "" : root.innerText || root.textContent || "";
      const text = rawText ? rawText.replace(/[ \t]{2,}/g, " ").replace(/\n{3,}/g, "\n\n").trim() : "";
      const selector = "a,button,input,textarea,select,[role=button],[role=textbox],[role=combobox],[role=listbox],[role=checkbox],[role=radio],[role=switch],[role=tab],[role=menuitem],[role=searchbox],[role=spinbutton],[role=slider],[contenteditable=true],summary";
      const candidates = [], iframes = [], roots = [root];
      if (max > 0 && root.matches?.(selector)) candidates.push(root);
      for (let i = 0; max > 0 && i < roots.length; i++) {
        for (const el of roots[i].querySelectorAll(selector)) candidates.push(el);
        for (const frame of roots[i].querySelectorAll("iframe")) {
          if (frame.tagName === "IFRAME" && iframes.length < 10 && visible(frame)) {
            const rawSrc = frame.getAttribute("src") || "";
            const cleanSrc = rawSrc.startsWith("about:") || rawSrc.startsWith("data:") ? rawSrc.slice(0, 80) : rawSrc.split(/[?#]/)[0];
            const childFrameId = typeof browser.runtime?.getFrameId === "function" ? (() => { try { return browser.runtime.getFrameId(frame); } catch (_) { return null; } })() : null;
            iframes.push({
              ...(Number.isInteger(childFrameId) ? {childFrameId} : {}),
              ...(cleanSrc ? {src: cleanSrc} : {}),
              ...(frame.title ? {title: frame.title.slice(0, 120)} : {}),
              ...(frame.name ? {name: frame.name.slice(0, 80)} : {}),
              ...(frame.id ? {id: frame.id.slice(0, 80)} : {})
            });
          }
        }
        for (const el of roots[i].querySelectorAll("*")) { const sr = getShadowRootFast(el); if (sr) roots.push(sr); }
      }
      let selected;
      let hasCombobox = false;
      const rectCache = !args.includeHidden ? new WeakMap() : null;
      if (args.includeHidden) {
        selected = candidates;
        hasCombobox = true;
      } else {
        selected = [];
        const hasCheckVis = typeof Element !== "undefined" && typeof Element.prototype?.checkVisibility === "function";
        for (const el of candidates) {
          if (!el?.isConnected) continue;
          const rect = el.getBoundingClientRect();
          if (rect.width <= 0 || rect.height <= 0) continue;
          if (hasCheckVis && typeof el.checkVisibility === "function") {
            const style = getComputedStyle(el);
            if (style.display === "none" || style.visibility === "hidden" || style.visibility === "collapse") continue;
            if (style.display !== "contents" && !el.checkVisibility({checkOpacity: false, checkVisibilityCSS: true})) continue;
          } else {
            const style = getComputedStyle(el);
            if (style.display === "none" || style.visibility === "hidden" || style.visibility === "collapse") continue;
          }
          const role = roleOf(el);
          if (role === "combobox") hasCombobox = true;
          rectCache.set(el, {rect, visible: true, role});
          selected.push(el);
        }
      }
      const wantsOptions = responseFields === null || responseFields.has("type") || responseFields.has("options");
      const consumedListboxes = new Set();
      if (wantsOptions && hasCombobox) {
        for (const el of selected) {
          const cachedRole = rectCache?.get(el)?.role ?? roleOf(el);
          if (cachedRole === "combobox") {
            for (const [prop, attr] of [["ariaControlsElements", "aria-controls"], ["ariaOwnsElements", "aria-owns"]]) {
              let foundAny = false;
              for (const controlled of resolveAriaElements(el, prop, attr)) {
                if ((controlled.querySelectorAll?.('[role="option"]')?.length || 0) > 0) {
                  consumedListboxes.add(controlled);
                  foundAny = true;
                  break;
                }
              }
              if (foundAny) break;
            }
          }
        }
      }
      const filteredSelected = consumedListboxes.size
        ? selected.filter(el => !(consumedListboxes.has(el) && (rectCache?.get(el)?.role ?? roleOf(el)) === "listbox" && !accessibleName(el)))
        : selected;
      return {url: location.href, title: document.title, readyState: document.readyState,
        text: text.slice(textOffset, textOffset + limit), textLength: text.length, textTruncated: textOffset + limit < text.length,
        elements: filteredSelected.slice(offset, offset + max).map(el => describe(el, cache, args.selectors !== false, responseFields, consumedListboxes, rectCache?.get(el) || null)),
        elementCount: max > 0 ? filteredSelected.length : null, ...(max === 0 ? {elementsComplete: false} : {}), nextOffset: offset + max < filteredSelected.length ? offset + max : null,
        ...(iframes.length ? {iframes} : {}),
        scroll: position(window), viewport: viewportInfo(), documentId: epoch};
    }
    // CSS selectors also match hidden copies (app shells keep many); semantic queries already skip them.
    if (op === "locate") { const matches = semanticArgs(args) || args.ref || args.includeHidden ? find(args) : find(args).filter(el => visible(el)), cache = new WeakMap(); return {count: matches.length, elements: matches.slice(0, Math.min(500, Math.max(0, Number(args.maxElements ?? 100)))).map(el => describe(el, cache, args.selectors !== false, responseFields))}; }
    if (op === "scroll") {
      const mode = args.mode || "relative", behavior = args.behavior || "instant";
      if (!["relative", "absolute", "intoView"].includes(mode) || !["instant", "smooth", "auto"].includes(behavior)) fail("INVALID_ARGUMENT", "Unknown scroll mode or behavior");
      const element = args.selector || args.ref || semanticArgs(args) ? one(args) : null;
      if (mode === "intoView" && !element) fail("INVALID_ARGUMENT", "intoView requires selector or ref");
      // intoView reports the container that actually moved; a window scroll falls back to the main inner scroller.
      const target = mode === "intoView" ? scrollContainer(element) : element || mainScroller(), before = position(target);
      if (mode === "intoView") element.scrollIntoView({block: args.block || "center", inline: "nearest", behavior});
      else {
        const x = Number(args.x ?? (mode === "relative" ? 0 : before.x)), y = Number(args.y ?? (mode === "relative" ? 500 : before.y));
        if (!Number.isFinite(x) || !Number.isFinite(y)) fail("INVALID_ARGUMENT", "Scroll coordinates must be finite");
        if (mode === "relative") target.scrollBy({left: x, top: y, behavior});
        else target.scrollTo({left: x, top: y, behavior});
      }
      if (behavior === "smooth") await new Promise(resolve => {
        let last = position(target), quiet = 0;
        const started = performance.now();
        const timer = setInterval(() => {
          const current = position(target);
          quiet = current.x === last.x && current.y === last.y ? quiet + 1 : 0; last = current;
          if (quiet >= 3 || performance.now() - started > 2000) { clearInterval(timer); resolve(); }
        }, 50);
      });
      return {before, after: position(target), window: position(window), ...(target !== window ? {container: {ref: reference(target), tag: target.tagName.toLowerCase()}} : {})};
    }
    const el = one(args);
    if (op === "inspect") {
      const result = describe(el);
      result.focused = el === el.getRootNode().activeElement;
      result.readOnly = !!el.readOnly;
      if ("value" in el) {
        const ac = el.getAttribute?.("autocomplete") || "";
        if (el.type === "password" || SENSITIVE_AUTOCOMPLETE.test(ac)) result.value = "•••";
        else result.value = String(el.value).slice(0, 4096);
      }
      if (el instanceof HTMLSelectElement) result.options = [...el.options].map(option => ({value: option.value, text: option.text, selected: option.selected, disabled: option.disabled}));
      if (el.isContentEditable) result.value = el.textContent.slice(0, 4096);
      if (args.layout === true) result.layout = layoutInfo(el);
      return result;
    }
    actionable(el, args, ["fill", "type", "clear", "press"].includes(op));
    if (op === "click" || op === "double_click") {
      const res = await observeEffect(el, async () => {
        const point = await mouseClick(el, args, 1);
        if (op === "double_click") { await mouseClick(el, args, 2); el.dispatchEvent(new MouseEvent("dblclick", {...point, detail: 2})); }
        return {ok: true, ref: reference(el)};
      });
      if (args.waitForSettle) res.pageSettle = await waitForDomSettle(args.waitForSettle, args.timeoutMs, el);
      return res;
    }
    if (op === "hover") {
      const point = await pointer(el, args);
      for (const name of ["mouseover", "mouseenter", "mousemove"]) el.dispatchEvent(new MouseEvent(name, {...point, bubbles: name !== "mouseenter"}));
      return {ok: true};
    }
    if (op === "focus") { el.focus({preventScroll: true}); return {focused: el === el.getRootNode().activeElement}; }
    if (["fill", "type", "clear"].includes(op)) {
      el.focus({preventScroll: true});
      const text = op === "clear" ? "" : String(args.value ?? "");
      if (op === "type") {
        for (const key of text) {
          if (el.dispatchEvent(new KeyboardEvent("keydown", {key, code: keyboardCode(key), bubbles: true, cancelable: true}))) insertText(el, key);
          el.dispatchEvent(new KeyboardEvent("keyup", {key, code: keyboardCode(key), bubbles: true}));
        }
      } else setText(el, text, op === "clear" ? "deleteContentBackward" : "insertText");
      el.dispatchEvent(new Event("change", {bubbles: true, composed: true}));
      return {ok: true, length: editableText(el).length};
    }
    if (op === "select") {
      if (el instanceof HTMLSelectElement) {
        const values = args.values || [String(args.value ?? "")];
        if (!Array.isArray(values) || !values.length || (!el.multiple && values.length !== 1)) fail("INVALID_ARGUMENT", "Invalid selected values");
        for (const value of values) if (![...el.options].some(option => option.value === value && !option.disabled && !option.parentElement.disabled)) fail("INVALID_VALUE", "Option missing or disabled");
        for (const option of el.options) option.selected = values.includes(option.value);
        el.dispatchEvent(new Event("input", {bubbles: true, composed: true})); el.dispatchEvent(new Event("change", {bubbles: true, composed: true}));
        return {values: [...el.selectedOptions].map(option => option.value)};
      }
      const role = roleOf(el);
      if (role === "combobox" || role === "listbox" || el.getAttribute?.("aria-haspopup") === "listbox") {
        const values = args.values || [String(args.value ?? "")];
        if (!Array.isArray(values) || values.length !== 1 || !values[0]) fail("INVALID_ARGUMENT", "Invalid selected values");
        const targetValue = values[0];
        const normTarget = normalized(targetValue), lowerTarget = normTarget.toLowerCase();
        const findOption = () => {
          const candidates = [...new Set([...(el.querySelectorAll?.('[role="option"]') || []), ...comboboxOptions(el), ...portalComboboxOptions(el)])].filter(opt => opt.getAttribute?.("aria-disabled") !== "true");
          return candidates.find(opt => opt.getAttribute?.("data-value") === targetValue || opt.getAttribute?.("value") === targetValue || normalized(opt.innerText || opt.textContent) === normTarget)
            || candidates.find(opt => (opt.getAttribute?.("data-value") || "").toLowerCase() === lowerTarget || (opt.getAttribute?.("value") || "").toLowerCase() === lowerTarget || normalized(opt.innerText || opt.textContent).toLowerCase() === lowerTarget);
        };
        let matched = findOption();
        if (!matched) {
          if (el.getAttribute?.("aria-expanded") !== "true") {
            await mouseClick(el, args, 1);
            await waitForDomSettle(80, args.timeoutMs, el);
          }
          matched = findOption();
        }
        if (!matched) fail("INVALID_VALUE", "Option missing or disabled");
        await mouseClick(matched, args, 1);
        return {values: [targetValue]};
      }
      fail("INVALID_TARGET", "select requires a select element");
    }
    if (op === "check") {
      if (typeof HTMLInputElement === "function" && el instanceof HTMLInputElement && ["checkbox", "radio"].includes(el.type)) {
        const checked = args.checked ?? true;
        if (typeof checked !== "boolean" || (el.type === "radio" && !checked)) fail("INVALID_ARGUMENT", "Radio buttons can only be checked; checked must be boolean");
        if (el.checked !== checked) el.click();
        return {checked: el.checked};
      }
      const role = roleOf(el);
      if (!["checkbox", "radio", "switch", "menuitemcheckbox", "menuitemradio"].includes(role)) fail("INVALID_TARGET", "check requires checkbox or radio");
      const checked = args.checked ?? true;
      if (typeof checked !== "boolean" || ((role === "radio" || role === "menuitemradio") && !checked)) fail("INVALID_ARGUMENT", "Radio buttons can only be checked; checked must be boolean");
      const currentChecked = el.getAttribute?.("aria-checked") === "true";
      if (currentChecked !== checked) await mouseClick(el, args, 1);
      return {checked: el.getAttribute?.("aria-checked") === "true"};
    }
    if (op === "press") {
      const res = await observeEffect(el, () => pressKey(el, args));
      if (args.waitForSettle) res.pageSettle = await waitForDomSettle(args.waitForSettle, args.timeoutMs, el);
      return res;
    }
    fail("UNSUPPORTED_OPERATION", "Unsupported page operation");
  }
  function keyboardCode(key) {
    if (/^[a-z]$/i.test(key)) return "Key" + key.toUpperCase();
    if (/^[0-9]$/.test(key)) return "Digit" + key;
    if (/^F([1-9]|1[0-9]|2[0-4])$/.test(key)) return key;
    const codes = {" ": "Space", Shift: "ShiftLeft", Control: "ControlLeft", Alt: "AltLeft", Meta: "MetaLeft"};
    return codes[key] || (["Enter", "Tab", "Escape", "Backspace", "Delete", "Home", "End", "PageUp", "PageDown", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Insert", "CapsLock"].includes(key) ? key : "");
  }
  async function pressKey(el, args) {
    const duration = inputDuration(args);
    el.focus({preventScroll: true});
    const keys = String(args.key || "").split("+");
    let key = keys.pop();
    if (!key) fail("INVALID_ARGUMENT", "key required");
    if (key === "Space") key = " ";
    if (key === "Esc") key = "Escape";
    if (args.inputMode !== undefined && !["auto", "page"].includes(args.inputMode)) fail("INVALID_ARGUMENT", "inputMode must be auto or page");
    if (args.code !== undefined && (typeof args.code !== "string" || !/^[A-Za-z][A-Za-z0-9]{0,63}$/.test(args.code))) fail("INVALID_ARGUMENT", "Invalid keyboard code");
    if (args.location !== undefined && (!Number.isInteger(args.location) || args.location < 0 || args.location > 3)) fail("INVALID_ARGUMENT", "Invalid keyboard location");
    const code = args.code ?? keyboardCode(key);
    const location = args.location ?? (/Right$/.test(code) ? 2 : /Left$/.test(code) ? 1 : /^Numpad/.test(code) ? 3 : 0);
    const modifiers = {ctrlKey: keys.includes("Control") || key === "Control", metaKey: keys.includes("Meta") || key === "Meta", shiftKey: keys.includes("Shift") || key === "Shift", altKey: keys.includes("Alt") || key === "Alt"};
    const init = {key, code, location, ...modifiers, bubbles: true, cancelable: true};
    const editable = el.isContentEditable || el instanceof HTMLTextAreaElement || (el instanceof HTMLInputElement && !["button", "submit", "reset", "checkbox", "radio", "file", "image", "range", "color"].includes(el.type));
    const lifetime = inputLifetime();
    try {
    const allowed = el.dispatchEvent(new KeyboardEvent("keydown", init));
    if (allowed && args.inputMode !== "page") {
      if ((modifiers.ctrlKey || modifiers.metaKey) && key.toLowerCase() === "a" && typeof el.select === "function") el.select();
      else if ((modifiers.ctrlKey || modifiers.metaKey) && key.toLowerCase() === "a" && el.isContentEditable) { const selection = window.getSelection(); selection.removeAllRanges(); const range = document.createRange(); range.selectNodeContents(el); selection.addRange(range); }
      else if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(key) && el.selectionStart !== null && typeof el.setSelectionRange === "function") {
        const start = el.selectionStart, end = el.selectionEnd, length = editableText(el).length;
        const target = key === "Home" ? 0 : key === "End" ? length : key === "ArrowLeft" ? Math.max(0, (modifiers.shiftKey ? end : start) - (start !== end && !modifiers.shiftKey ? 0 : 1)) : Math.min(length, end + (start !== end && !modifiers.shiftKey ? 0 : 1));
        el.setSelectionRange(modifiers.shiftKey ? Math.min(start, target) : target, modifiers.shiftKey ? Math.max(start, target) : target);
      }
      else if ((key === "Enter" || key === " " || key === "Space") && ["button", "checkbox", "radio", "link"].includes(roleOf(el))) el.click();
      else if (key === "Enter" && el instanceof HTMLInputElement && el.form) el.form.requestSubmit();
      else if (key === "Enter" && el instanceof HTMLTextAreaElement) insertText(el, "\n", "insertLineBreak");
      else if (editable && ["Backspace", "Delete"].includes(key)) {
        const value = editableText(el), start = el.selectionStart ?? value.length, end = el.selectionEnd ?? value.length;
        const from = start === end && key === "Backspace" ? Math.max(0, start - 1) : start;
        const to = start === end && key === "Delete" ? Math.min(value.length, end + 1) : end;
        setText(el, value.slice(0, from) + value.slice(to), key === "Backspace" ? "deleteContentBackward" : "deleteContentForward");
        if (typeof el.setSelectionRange === "function" && el.selectionStart !== null) el.setSelectionRange(from, from);
      } else if (key === "Tab") {
        const fields = [...document.querySelectorAll("a[href],button,input,textarea,select,[tabindex],[contenteditable=true]")].filter(element => visible(element) && enabled(element) && element.tabIndex >= 0);
        const next = fields[(fields.indexOf(el) + (modifiers.shiftKey ? -1 : 1) + fields.length) % fields.length]; next?.focus({preventScroll: true});
      } else if (editable && key.length === 1 && !modifiers.ctrlKey && !modifiers.metaKey && !modifiers.altKey) insertText(el, key);
    }
    await lifetime.wait(duration);
    return {ok: true, defaultPrevented: !allowed, key, code, location, durationMs: duration, trustedEvents: false};
    } finally { try { el.dispatchEvent(new KeyboardEvent("keyup", {...init, ...(key === "Shift" ? {shiftKey: false} : key === "Control" ? {ctrlKey: false} : key === "Alt" ? {altKey: false} : key === "Meta" ? {metaKey: false} : {})})); } finally { lifetime.close(); } }
  }
  const listener = message => {
    if (message?.type !== "browser-bridge.command" || globalThis.__browserBridgePageVersion !== engineVersion) return undefined;
    if (message.engineVersion && message.engineVersion !== engineVersion) return Promise.resolve({engineVersion, error: {code: "ENGINE_VERSION_MISMATCH", message: "Reload this tab to update the page interaction engine"}});
    return execute(message.op, message.args || {}).then(result => ({engineVersion, result})).catch(error => ({engineVersion, error: {code: error.code || "PAGE_ERROR", message: error.message, ...(typeof error.actionMayHaveOccurred === "boolean" ? {actionMayHaveOccurred: error.actionMayHaveOccurred} : {}), ...(error.nextSteps ? {nextSteps: error.nextSteps} : {})}}));
  };
  globalThis.__browserBridgePageListener = listener;
  browser.runtime.onMessage.addListener(listener);
})();
