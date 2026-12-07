/* Fixed commands, resident page engine and event-driven long polling. */
const PAGE_OPERATIONS = new Set(globalThis.BrowserBridgeOperations?.pageOperations || ["read", "inspect", "locate", "click", "click_point", "drag", "double_click", "hover", "focus", "fill", "type", "clear", "select", "check", "press", "scroll", "wait", "webmcp_discover", "webmcp_invoke"]);
const TAB_OPERATIONS = new Set(globalThis.BrowserBridgeOperations?.backgroundOperations || ["tabs", "open", "activate", "foreground", "close", "reload", "navigate", "back", "forward", "frames", "screenshot", "capabilities", "viewport", "batch", "acquire_lease", "release_lease"]);
let connected = false, lastError = "", lastEndpoint = "";
let config = {}, generation = 0;
const activeRequests = new Set(), transportWaiters = new Set();
const results = [], tabJobs = new Map(), connectionRuntimes = new Map();
const MAX_OUTSTANDING = 32, MAX_EXECUTING = 4;
let outstanding = 0, executing = 0, barrier = Promise.resolve();
const executionWaiters = [];
function notifyTransport() { for (const resolve of transportWaiters) resolve(); transportWaiters.clear(); }
function waitForTransport() { return new Promise(resolve => transportWaiters.add(resolve)); }
function sessionCurrent(current) {
  if (!current.connectionId) return generation === current.generation;
  return connectionRuntimes.get(current.connectionId) === current.runtime && current.runtime.active;
}
function authorized(current) { return config.enabled === true && sessionCurrent(current); }
function finishOutstanding(current) {
  outstanding--;
  if (current.runtime) current.runtime.outstanding--;
}
function profilesFor(storage) {
  if (typeof normalizeBridgeConnections === "function") return normalizeBridgeConnections(storage);
  // Isolated legacy test harnesses load background.js alone; shipped builds
  // always load the shared validator before this file.
  if (storage.connections !== undefined) throw Error("Connection schema unavailable");
  return storage.url && storage.token && storage.device ? [{...storage, id: "legacy", name: "Collegamento esistente", enabled: true}] : [];
}
async function acquireExecution() {
  if (executing < MAX_EXECUTING) { executing++; return; }
  await new Promise(resolve => executionWaiters.push(resolve));
}
function releaseExecution() {
  const next = executionWaiters.shift();
  if (next) next(); else executing--;
}
function scheduleCommand(command, current) {
  // Commands on the same tab stay ordered. Commands changing the active tab,
  // batches and implicit-tab commands are barriers across all earlier work.
  const tabId = command.args?.tabId;
  const perTab = tabId != null && command.op !== "open" && command.op !== "activate" && command.op !== "foreground" && command.op !== "close" && command.op !== "viewport" && command.op !== "batch";
  const key = String(tabId);
  const dependencies = perTab ? [barrier, tabJobs.get(key)] : [barrier, ...tabJobs.values()];
  outstanding++;
  if (current.runtime) current.runtime.outstanding++;
  const job = Promise.all(dependencies.filter(Boolean)).then(async () => {
    await acquireExecution();
    const started = performance.now();
    let completion;
    try {
      if (!authorized(current)) throw Error("Control disabled before execution");
      completion = {device: current.device, id: command.id, result: await execute(command, current)};
    } catch (error) {
      completion = {device: current.device, id: command.id, error: (error.code ? error.code + ": " : "") + error.message};
    } finally { releaseExecution(); }
    completion.durationMs = performance.now() - started;
    if (authorized(current)) (current.runtime?.results || results).push({payload: completion, current});
    else finishOutstanding(current);
    notifyTransport();
  });
  if (perTab) {
    tabJobs.set(key, job);
    job.then(() => { if (tabJobs.get(key) === job) tabJobs.delete(key); });
  } else { barrier = job; tabJobs.clear(); }
  return job;
}
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const tabInFlight = new Map();
const IGNORED_NET_URL = /google-analytics\.com|googletagmanager\.com|doubleclick\.net|analytics\.|\/beacon\b|\/collect\b|\/telemetry\b/i;
if (browser.webRequest?.onBeforeRequest) {
  const netFilter = {urls: ["<all_urls>"], types: ["main_frame", "sub_frame", "xmlhttprequest"]};
  const dropRequest = details => {
    const map = tabInFlight.get(details.tabId);
    if (map) { map.delete(details.requestId); if (!map.size) tabInFlight.delete(details.tabId); }
  };
  browser.webRequest.onBeforeRequest.addListener(details => {
    if (details.tabId < 0 || IGNORED_NET_URL.test(details.url || "")) return;
    let map = tabInFlight.get(details.tabId);
    if (!map) { map = new Map(); tabInFlight.set(details.tabId, map); }
    map.set(details.requestId, Date.now());
  }, netFilter);
  browser.webRequest.onHeadersReceived?.addListener?.(details => {
    if (details.responseHeaders?.some(h => h.name?.toLowerCase() === "content-type" && /text\/event-stream/i.test(h.value || ""))) {
      dropRequest(details);
    }
  }, netFilter, ["responseHeaders"]);
  browser.webRequest.onCompleted?.addListener?.(dropRequest, netFilter);
  browser.webRequest.onErrorOccurred?.addListener?.(dropRequest, netFilter);
}
const managedPopupOpener = new Map();
browser.tabs?.onRemoved?.addListener?.(closedId => {
  tabInFlight.delete(closedId);
  const openerId = managedPopupOpener.get(closedId);
  if (openerId != null) {
    managedPopupOpener.delete(closedId);
    browser.tabs.update?.(openerId, {active: true}).catch?.(() => {});
  }
});
async function waitNetworkIdle(tabId, sinceTs, maxMs = 1500) {
  if (!browser.webRequest?.onBeforeRequest) return;
  const deadline = Date.now() + maxMs;
  while (Date.now() < deadline) {
    const map = tabInFlight.get(tabId);
    const now = Date.now();
    let active = 0;
    if (map) {
      for (const [reqId, started] of map) {
        if (now - started > 1500) map.delete(reqId);
        else if (started >= sinceTs - 50) active++;
      }
    }
    if (active === 0) return;
    await delay(25);
  }
}
function checkURL(value) {
  const url = new URL(value);
  if (!["http:", "https:"].includes(url.protocol)) throw Error("Only HTTP(S) page URLs allowed");
  return url.href;
}
function waitForTab(tabId, timeout = 10000, options = {}) {
  return new Promise((resolve, reject) => {
    let finished = false, observedNavigation = false;
    const timer = setTimeout(() => finish(Error("Navigation timed out")), timeout);
    function finish(error, tab) {
      if (finished) return;
      finished = true; clearTimeout(timer);
      browser.tabs.onUpdated?.removeListener?.(updated); browser.tabs.onRemoved?.removeListener?.(removed);
      browser.webNavigation?.onCommitted?.removeListener?.(committed);
      error ? reject(error) : resolve(tab);
    }
    function ready(tab) {
      // A newly-created Android tab can initially report about:blank/complete.
      // An existing tab can still report the previous document while its
      // navigation API promise resolves. Neither is the requested completion.
      if (!tab || tab.status !== "complete" || !/^https?:/i.test(tab.url || "")) return;
      if (options.action && !observedNavigation && tab.url === options.previousURL) return;
      finish(null, tab);
    }
    function updated(id, change, tab) {
      if (id !== tabId) return;
      if (change.status === "loading" || (change.url && change.url !== options.previousURL)) observedNavigation = true;
      if (change.status === "complete") ready(tab);
    }
    function committed(details) {
      if (details.tabId === tabId && details.frameId === 0) observedNavigation = true;
    }
    function removed(id) { if (id === tabId) finish(Error("Tab closed during navigation")); }
    browser.tabs.onUpdated?.addListener?.(updated); browser.tabs.onRemoved?.addListener?.(removed);
    browser.webNavigation?.onCommitted?.addListener?.(committed);
    // Listeners exist before invoking the navigation, including instant cached
    // loads and redirects. Creation is the exception: its tab ID arrives first.
    Promise.resolve().then(() => options.action?.()).then(() => browser.tabs.get(tabId)).then(ready).catch(error => finish(error));
  });
}
async function sendPage(tabId, op, args) {
  const requested = Number(args.timeoutMs ?? 5000);
  const settleExtra = args.waitForSettle ? Math.min(5000, Math.max(250, Number(args.timeoutMs ?? 3000))) : 0;
  const limit = op === "webmcp_invoke" ? Math.min(15000, Math.max(1, Number(args.timeoutMs ?? 15000))) + 6500 : op === "wait" ? Math.min(15000, Math.max(0, Number.isFinite(requested) ? requested : 5000)) + settleExtra + 1500 : 10000 + settleExtra;
  let timer;
  const deadline = {expired: false};
  try {
    // Android can suspend an inactive tab's message reply and its page timers.
    // The background deadline releases scheduling barriers without retrying an
    // action or claiming that its late completion has been canceled.
    return await Promise.race([sendPageMessage(tabId, op, args, deadline), new Promise((_, reject) => {
      timer = setTimeout(() => { deadline.expired = true; reject(Object.assign(Error("Page response timed out; an inactive Android tab may be suspended. Run foreground for this tab and open Firefox on Android. The action may still complete; do not repeat it automatically."), {code: "PAGE_RESPONSE_TIMEOUT"})); }, limit);
    })]);
  } finally { clearTimeout(timer); }
}
async function sendPageMessage(tabId, op, args, deadline) {
  const assertLive = () => {
    if (deadline.expired) throw Object.assign(Error("Page response deadline passed; the action was not retried."), {code: "PAGE_RESPONSE_TIMEOUT"});
  };
  const options = {frameId: args.frameId ?? 0};
  if (typeof args.frameDocumentId === "string" && args.frameDocumentId) options.documentId = args.frameDocumentId;
  const message = {type: "browser-bridge.command", engineVersion: browser.runtime.getManifest().version, op, args};
  let response;
  if (op === "webmcp_discover" || op === "webmcp_invoke") {
    for (const file of ["webmcp_settings.js", "webmcp_adapter.js"]) {
      assertLive(); await browser.tabs.executeScript(tabId, {file, frameId: options.frameId, matchAboutBlank: true, runAt: "document_start"});
    }
  }
  try { assertLive(); response = await browser.tabs.sendMessage(tabId, message, options); }
  catch (error) {
    if (!/receiving end|establish connection|message port|No matching message handler/i.test(error.message)) throw error;
    // Existing tabs after an extension update may not yet have the resident engine.
    assertLive();
    await browser.tabs.executeScript(tabId, {file: "page.js", frameId: options.frameId, matchAboutBlank: true, runAt: "document_start"});
    assertLive();
    response = await browser.tabs.sendMessage(tabId, message, options);
  }
  if (response?.error?.code === "ENGINE_VERSION_MISMATCH") {
    // The version handshake rejected the action before execution, so replacing
    // the fixed resident engine and sending it once is safe after an upgrade.
    assertLive();
    await browser.tabs.executeScript(tabId, {file: "page.js", frameId: options.frameId, matchAboutBlank: true, runAt: "document_start"});
    assertLive();
    response = await browser.tabs.sendMessage(tabId, message, options);
  }
  if (response?.engineVersion && response.engineVersion !== message.engineVersion) throw Error("Page engine version mismatch; reload this tab");
  if (response?.error) throw Object.assign(Error(response.error.message), {code: response.error.code, actionMayHaveOccurred: response.error.actionMayHaveOccurred, nextSteps: response.error.nextSteps});
  if (!response || !("result" in response)) throw Error("Page engine did not return a result");
  return response.result;
}
async function desktopViewport(tab, args) {
  const width = args.width, height = args.height;
  if (!Number.isInteger(width) || width < 320 || width > 3840 || !Number.isInteger(height) || height < 320 || height > 2160) throw Object.assign(Error("Viewport width must be 320–3840 and height 320–2160 CSS pixels"), {code: "INVALID_ARGUMENT"});
  const platform = typeof browser.runtime.getPlatformInfo === "function" ? await browser.runtime.getPlatformInfo() : null;
  if (!platform || platform.os === "android" || !["linux", "mac", "win", "openbsd"].includes(platform.os) || typeof browser.windows?.get !== "function" || typeof browser.windows?.update !== "function" || !Number.isInteger(tab.windowId)) {
    throw Object.assign(Error("Desktop viewport resizing requires Firefox desktop window APIs. Android layout follows the device screen; inspect read.viewport and rotate or resize the device manually."), {code: "UNSUPPORTED_OPERATION"});
  }
  checkURL(tab.url);
  const snapshot = () => sendPage(tab.id, "read", {text: false, maxElements: 0, selectors: false});
  let observed = await snapshot(), actual = observed.viewport;
  if (!actual || !(actual.width > 0 && actual.height > 0)) throw Object.assign(Error("A rendered page viewport is required before desktop resizing; foreground this tab and retry"), {code: "VIEWPORT_UNAVAILABLE"});
  let attempts = 0;
  for (; attempts < 2 && (actual.width !== width || actual.height !== height);) {
    const window = await browser.windows.get(tab.windowId);
    if (!(Number.isFinite(window.width) && Number.isFinite(window.height))) throw Object.assign(Error("Desktop window geometry is unavailable in this Firefox build"), {code: "UNSUPPORTED_OPERATION"});
    const targetWidth = Math.max(320, Math.min(4096, Math.round(window.width + width - actual.width)));
    const targetHeight = Math.max(320, Math.min(2400, Math.round(window.height + height - actual.height)));
    await browser.windows.update(tab.windowId, {state: "normal", width: targetWidth, height: targetHeight});
    attempts++;
    // Window API completion can precede the content resize event. Measure a
    // bounded settling interval before issuing another native window update.
    const deadline = performance.now() + 500;
    do {
      observed = await snapshot(); actual = observed.viewport;
      if (actual?.width === width && actual?.height === height) break;
      if (performance.now() >= deadline) break;
      await delay(50);
    } while (true);
    if (!actual || !(actual.width > 0 && actual.height > 0)) throw Object.assign(Error("The window may already have changed, but its rendered viewport is unavailable; inspect read.viewport before retrying"), {code: "VIEWPORT_MEASUREMENT_UNAVAILABLE"});
  }
  const matched = actual.width === width && actual.height === height;
  return {tabId: tab.id, windowId: tab.windowId, requested: {width, height}, actual, matched, verified: matched, attempts,
    desktopOnly: true, affectsWindowTabs: true,
    ...(matched ? {} : {nextStep: "The browser did not reach the requested viewport. Use actual dimensions for this audit; do not claim the requested size was verified."})};
}
// Leases coordinate all broker connections inside this extension. They do not
// isolate browser sessions or prevent the human from using the tab.
const tabLeases = new Map();
const leaseEpoch = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
let leaseSequence = 0;
const LEASE_READS = new Set(["read", "inspect", "locate", "wait", "frames", "screenshot", "webmcp_discover"]);
function leaseError(code, message) { return Object.assign(Error(message), {code}); }
function liveLease(tabId) {
  const lease = tabLeases.get(tabId);
  if (lease && (lease.deadline <= performance.now() || !sessionCurrent(lease.owner))) {
    tabLeases.delete(tabId); return null;
  }
  return lease;
}
function sameLeaseOwner(lease, current, args) {
  return lease.owner.runtime === current?.runtime && lease.owner.connectionId === current?.connectionId &&
    lease.workflowId === args.workflowId && lease.generation === args.leaseGeneration;
}
function leaseCommand(op, tabId, args, current) {
  if (!current?.runtime || !current.connectionId || !authorized(current)) throw leaseError("LEASE_OWNER_REQUIRED", "Lease requires an authorized connection");
  if (!Number.isInteger(args.tabId) || args.tabId < 0 || typeof args.workflowId !== "string" || !/^[A-Za-z0-9_.:-]{1,128}$/.test(args.workflowId)) throw leaseError("INVALID_ARGUMENT", "Lease requires explicit integer tabId and a workflowId of 1–128 identifier characters");
  const existing = liveLease(tabId);
  if (op === "release_lease") {
    if (!existing || !sameLeaseOwner(existing, current, args)) throw leaseError("LEASE_STALE", "Lease expired or ownership changed; do not repeat an uncertain action");
    tabLeases.delete(tabId); return {released: true, tabId};
  }
  const ttlMs = args.ttlMs ?? 30000;
  if (!Number.isInteger(ttlMs) || ttlMs < 1 || ttlMs > 60000) throw leaseError("INVALID_ARGUMENT", "ttlMs must be an integer from 1 to 60000");
  if (existing) {
    if (!sameLeaseOwner(existing, current, args)) throw leaseError("TAB_LEASED", "Tab belongs to an active workflow; wait for release or expiry");
    existing.deadline = performance.now() + ttlMs;
    return {tabId, workflowId: existing.workflowId, leaseGeneration: existing.generation, expiresInMs: ttlMs};
  }
  if (args.leaseGeneration != null) throw leaseError("LEASE_STALE", "Expired leases cannot be renewed; reconcile before acquiring a new workflow");
  for (const id of tabLeases.keys()) liveLease(id);
  if (tabLeases.size >= 256) throw leaseError("LEASE_LIMIT", "Too many leased tabs; release a workflow first");
  const lease = {owner: current, workflowId: args.workflowId, generation: `${leaseEpoch}:${++leaseSequence}`, deadline: performance.now() + ttlMs};
  tabLeases.set(tabId, lease);
  return {tabId, workflowId: lease.workflowId, leaseGeneration: lease.generation, expiresInMs: ttlMs};
}
function checkLease(op, tabId, args, current) {
  const lease = liveLease(tabId), supplied = args.workflowId != null || args.leaseGeneration != null;
  if (supplied && (!Number.isInteger(args.tabId) || !lease || !sameLeaseOwner(lease, current, args))) throw leaseError("LEASE_STALE", "Workflow lease is missing, expired or superseded; reconcile before acting");
  if (lease && !LEASE_READS.has(op) && !sameLeaseOwner(lease, current, args)) throw leaseError("TAB_LEASED", "Tab is reserved by another workflow; wait for release or expiry");
}
const SETTLE_OPS = new Set(["click", "double_click", "press", "navigate", "open", "reload", "back", "forward"]);
const COALESCE_PAGE_OPS = new Set(["fill", "type", "clear", "select", "check", "click", "double_click", "hover", "focus", "press", "scroll", "read", "locate", "inspect", "wait"]);
async function settleTab(tabId, waitForSettle, timeoutMs) {
  if (!waitForSettle) return null;
  const started = Date.now();
  try {
    const [pageSettle] = await Promise.all([
      sendPage(tabId, "wait", {state: "settled", waitForSettle, timeoutMs}),
      waitNetworkIdle(tabId, started, Math.min(1500, Number(timeoutMs ?? 1500)))
    ]);
    return pageSettle;
  } catch (_) {
    return null;
  }
}
async function withPopupAutoActivate(tabId, enabled, fn) {
  if (!enabled || (!browser.webNavigation?.onCreatedNavigationTarget?.addListener && !browser.tabs?.onCreated?.addListener)) {
    return await fn();
  }
  let spawnedTabId = null;
  const onTarget = details => {
    if (details?.sourceTabId === tabId && Number.isInteger(details.tabId) && details.tabId !== tabId) spawnedTabId = details.tabId;
  };
  const onCreated = created => {
    if (created?.openerTabId === tabId && Number.isInteger(created.id) && created.id !== tabId && !/^moz-extension:/i.test(created.url || "")) {
      spawnedTabId = created.id;
    }
  };
  browser.webNavigation?.onCreatedNavigationTarget?.addListener?.(onTarget);
  browser.tabs?.onCreated?.addListener?.(onCreated);
  const cleanupTimer = setTimeout(() => {
    browser.webNavigation?.onCreatedNavigationTarget?.removeListener?.(onTarget);
    browser.tabs?.onCreated?.removeListener?.(onCreated);
  }, 1500);
  try {
    const res = await fn();
    await Promise.resolve();
    if (spawnedTabId != null && typeof browser.tabs?.update === "function") {
      try { await browser.tabs.update(spawnedTabId, {active: true}); }
      catch (_) { await delay(40); try { await browser.tabs.update(spawnedTabId, {active: true}); } catch (_) {} }
      managedPopupOpener.set(spawnedTabId, tabId);
      if (res && typeof res === "object") res.tabSwitched = {from: tabId, to: spawnedTabId};
    }
    return res;
  } finally {
    clearTimeout(cleanupTimer);
    browser.webNavigation?.onCreatedNavigationTarget?.removeListener?.(onTarget);
    browser.tabs?.onCreated?.removeListener?.(onCreated);
  }
}
async function execute(command, current) {
  const {op, args = {}} = command;
  if (!PAGE_OPERATIONS.has(op) && !TAB_OPERATIONS.has(op)) throw Error("Unsupported operation");
  if (!globalThis.BrowserBridgeOperations?.validateArguments) throw Error("Operation contracts unavailable");
  globalThis.BrowserBridgeOperations.validateArguments(op, args);
  if (op === "capabilities") return {version: browser.runtime.getManifest().version,
    operations: [...TAB_OPERATIONS, ...PAGE_OPERATIONS], transport: "HTTP long-poll", trustedEvents: false,
    webMCP: {experimental: true, defaultEnabled: false, probeOperation: "webmcp_discover", nativeSupport: "probe-per-document", fallback: "DOM"}, frames: typeof browser.webNavigation?.getAllFrames === "function", screenshot: typeof browser.tabs.captureTab === "function",
    openShadowRoots: true, closedShadowRoots: true, nativeAndroidUI: false, foregroundAPI: {tabActivation: true, windowFocus: typeof browser.windows?.update === "function", androidOSForegroundGuaranteed: false}, workflowLeases: {maxTtlMs: 60000, crossBroker: true}, parallelTabs: true, maxParallelCommands: MAX_EXECUTING, desktopViewport: {requiresDesktop: true, requiresWindowAPIs: true, calibrationAttempts: 2},
    waitForSettle: true, autoActivate: true, matchAboutBlank: true};
  if (op === "batch") {
    if (!Array.isArray(args.steps) || args.steps.length < 1 || args.steps.length > 25 || args.steps.some(step => step.op === "batch")) throw Error("batch requires 1–25 non-nested steps");
    const results = [];
    const inheritedSettle = args.waitForSettle !== undefined ? {waitForSettle: args.waitForSettle} : {};
    const NAV_OPS = new Set(["navigate", "open", "reload"]);
    const stepArgsFor = (step, stepIndex) => {
      const base = {...(args.tabId == null ? {} : {tabId: args.tabId}), ...(args.workflowId == null ? {} : {workflowId: args.workflowId, leaseGeneration: args.leaseGeneration}), ...(SETTLE_OPS.has(step.op) ? inheritedSettle : {}), ...step.args};
      if (NAV_OPS.has(step.op) && stepIndex < args.steps.length - 1 && base.waitUntil === undefined && base.waitForSettle === undefined) {
        base.waitUntil = "complete";
      }
      return base;
    };
    for (let index = 0; index < args.steps.length;) {
      const first = args.steps[index], firstArgs = stepArgsFor(first, index);
      const runTabId = firstArgs.tabId, runFrameId = firstArgs.frameId ?? 0, runDocId = firstArgs.frameDocumentId;
      let end = index + 1;
      if (COALESCE_PAGE_OPS.has(first.op) && runTabId != null) {
        while (end < args.steps.length) {
          const next = args.steps[end], nextArgs = stepArgsFor(next, end);
          if (!COALESCE_PAGE_OPS.has(next.op) || nextArgs.tabId !== runTabId || (nextArgs.frameId ?? 0) !== runFrameId || nextArgs.frameDocumentId !== runDocId) break;
          end++;
        }
      }
      if (end - index >= 2) {
        let coalescedOk = false;
        try {
          const tab = await browser.tabs.get(Number(runTabId));
          if (!tab) throw Error("No active tab");
          checkURL(tab.url);
          const coalescedSteps = [];
          for (let j = index; j < end; j++) {
            const s = args.steps[j], sArgs = stepArgsFor(s, j);
            globalThis.BrowserBridgeOperations.validateArguments(s.op, sArgs);
            checkLease(s.op, tab.id, sArgs, current);
            coalescedSteps.push({op: s.op, args: sArgs});
          }
          const batchRes = await sendPage(tab.id, "page_batch", {steps: coalescedSteps, frameId: runFrameId, ...(runDocId ? {frameDocumentId: runDocId} : {})});
          if (batchRes && Array.isArray(batchRes.results)) {
            coalescedOk = true;
            for (const entry of batchRes.results) results.push(entry);
            if (batchRes.error) return {results, completed: results.length, error: {index: index + batchRes.error.index, code: batchRes.error.code || "ACTION_ERROR", message: batchRes.error.message}};
            index = end;
            continue;
          }
        } catch (error) {
          if (error.code !== "UNSUPPORTED_OPERATION") {
            return {results, completed: results.length, error: {index, code: error.code || "ACTION_ERROR", message: error.message}};
          }
        }
        if (coalescedOk) continue;
      }
      for (; index < end; index++) {
        const step = args.steps[index];
        try { results.push({op: step.op, result: await execute({op: step.op, args: stepArgsFor(step, index)}, current)}); }
        catch (error) { return {results, completed: results.length, error: {index, code: error.code || "ACTION_ERROR", message: error.message}}; }
      }
    }
    return {results, completed: results.length};
  }
  if (op === "tabs") return (await browser.tabs.query({})).map(tab => ({id: tab.id, title: tab.title, url: tab.url, active: tab.active, status: tab.status}));
  if (op === "open") {
    const shouldActivate = args.active !== undefined ? Boolean(args.active) : (args.autoActivate ?? true);
    const tab = await browser.tabs.create({url: checkURL(args.url), active: shouldActivate});
    if (shouldActivate) {
      if (typeof browser.tabs.update === "function") {
        try { await browser.tabs.update(tab.id, {active: true}); } catch (_) {}
      }
      if (typeof browser.windows?.update === "function" && Number.isInteger(tab.windowId)) {
        try { await browser.windows.update(tab.windowId, {focused: true}); } catch (_) {}
      }
    }
    if (args.waitUntil === "complete") await waitForTab(tab.id, args.timeoutMs);
    else if (args.waitForSettle) { try { await waitForTab(tab.id, Math.min(5000, Number(args.timeoutMs ?? 5000))); } catch (_) {} }
    const result = {id: tab.id, tabId: tab.id, active: shouldActivate, tabActivated: shouldActivate};
    if (args.waitForSettle) {
      const pageSettle = await settleTab(tab.id, args.waitForSettle, args.timeoutMs);
      if (pageSettle) result.pageSettle = pageSettle;
    }
    return result;
  }
  const tab = args.tabId != null ? await browser.tabs.get(Number(args.tabId)) : (await browser.tabs.query({active: true, currentWindow: true}))[0];
  if (!tab) throw Error("No active tab");
  if (op === "acquire_lease" || op === "release_lease") return leaseCommand(op, tab.id, args, current);
  checkLease(op, tab.id, args, current);
  if (op === "activate" || op === "foreground") {
    const activeTab = await browser.tabs.update(tab.id, {active: true});
    const windowId = activeTab?.windowId ?? tab.windowId;
    const windowFocusSupported = typeof browser.windows?.update === "function" && Number.isInteger(windowId);
    const result = {ok: true, tabId: tab.id, tabActivated: true, windowFocusSupported,
      windowFocusRequested: false, windowFocused: null, androidOSForegroundGuaranteed: false};
    if (windowFocusSupported) {
      try {
        const window = await browser.windows.update(windowId, {focused: true});
        result.windowFocusRequested = true; result.windowFocused = window?.focused ?? null;
      } catch (error) { result.windowFocusError = error.message; }
    }
    result.nextStep = "On Android, open Firefox and select the intended tab in its UI if needed; check read.viewport is nonzero before visual actions. Tab activation only confirms the Firefox extension state, not that the tab is rendered.";
    return result;
  }
  if (op === "viewport") return desktopViewport(tab, args);
  if (op === "close") { await browser.tabs.remove(tab.id); return {ok: true}; }
  if (op === "navigate") {
    const action = () => browser.tabs.update(tab.id, {url: checkURL(args.url)});
    if (args.waitUntil === "complete") await waitForTab(tab.id, args.timeoutMs, {previousURL: tab.url, action});
    else {
      await action();
      if (args.waitForSettle) { try { await waitForTab(tab.id, Math.min(5000, Number(args.timeoutMs ?? 5000)), {previousURL: tab.url}); } catch (_) {} }
    }
    const result = {id: tab.id};
    if (args.waitForSettle) {
      const pageSettle = await settleTab(tab.id, args.waitForSettle, args.timeoutMs);
      if (pageSettle) result.pageSettle = pageSettle;
    }
    return result;
  }
  if (op === "reload" || op === "back" || op === "forward") {
    const action = () => op === "reload" ? browser.tabs.reload(tab.id) : op === "back" ? browser.tabs.goBack(tab.id) : browser.tabs.goForward(tab.id);
    if (args.waitUntil === "complete") await waitForTab(tab.id, args.timeoutMs, {previousURL: tab.url, action});
    else {
      await action();
      if (args.waitForSettle) { try { await waitForTab(tab.id, Math.min(5000, Number(args.timeoutMs ?? 5000)), {previousURL: tab.url}); } catch (_) {} }
    }
    const result = {ok: true};
    if (args.waitForSettle) {
      const pageSettle = await settleTab(tab.id, args.waitForSettle, args.timeoutMs);
      if (pageSettle) result.pageSettle = pageSettle;
    }
    return result;
  }
  checkURL(tab.url);
  if (op === "frames") return (await browser.webNavigation.getAllFrames({tabId: tab.id})).map(frame => ({frameId: frame.frameId, parentFrameId: frame.parentFrameId, url: frame.url}));
  if (op === "screenshot") {
    if (typeof browser.tabs.captureTab !== "function") throw Error("Screenshot API is unavailable in this browser");
    const format = args.format || "jpeg", quality = args.quality ?? 80;
    if (!["jpeg", "png"].includes(format) || quality < 1 || quality > 100) throw Error("Invalid screenshot format or quality");
    let dataURL;
    try { dataURL = await browser.tabs.captureTab(tab.id, {format, quality}); }
    catch (error) {
      if (/not visible|invisible|not active|background|not currently displayed|not selected/i.test(error.message)) {
        throw Object.assign(Error("Tab is not visible. Run foreground for this tab, then open Firefox on Android if it remains in the background, and retry screenshot."), {code: "TAB_NOT_VISIBLE"});
      }
      throw error;
    }
    const [, mimeType, data] = dataURL.match(/^data:([^;]+);base64,(.+)$/);
    return {mimeType, data, tabId: tab.id};
  }
  if (op === "read" && (args.frameId == null || args.frameId === 0) && args.maxElements !== 0) {
    const result = await sendPage(tab.id, op, args);
    let childFrames = [];
    if (typeof browser.webNavigation?.getAllFrames === "function") {
      try {
        const allFrames = await browser.webNavigation.getAllFrames({tabId: tab.id}) || [];
        childFrames = allFrames.filter(frame => frame.frameId !== 0);
      } catch (_) {}
    }
    const domIframes = Array.isArray(result.iframes) ? result.iframes : [];
    if (childFrames.length > 0) {
      const used = new Set();
      result.frames = childFrames.slice(0, 10).map((frame, index) => {
        const baseUrl = (frame.url || "").split(/[?#]/)[0];
        let matchIdx = domIframes.findIndex((item, i) => !used.has(i) && Number.isInteger(item.childFrameId) && item.childFrameId === frame.frameId);
        if (matchIdx < 0) matchIdx = domIframes.findIndex((item, i) => !used.has(i) && item.src && (frame.url === item.src || baseUrl === item.src || frame.url?.startsWith(item.src)));
        if (matchIdx < 0 && frame.url === "about:blank") {
          matchIdx = domIframes.findIndex((item, i) => !used.has(i) && (!item.src || item.src === "about:blank"));
        }
        if (matchIdx < 0 && index < domIframes.length && !used.has(index)) {
          matchIdx = index;
        }
        const meta = matchIdx >= 0 ? (used.add(matchIdx), domIframes[matchIdx]) : null;
        return {
          frameId: frame.frameId,
          parentFrameId: frame.parentFrameId,
          url: frame.url,
          ...(meta?.title ? {title: meta.title} : {}),
          ...(meta?.name ? {name: meta.name} : {}),
          ...(meta?.id ? {id: meta.id} : {})
        };
      });
      delete result.iframes;
    }
    return result;
  }
  if (op === "click" || op === "double_click" || op === "press") {
    return await withPopupAutoActivate(tab.id, args.autoActivate !== false, () => sendPage(tab.id, op, args));
  }
  return await sendPage(tab.id, op, args);
}
const TERMINAL_RESULT_CODES = new Set(["COMMAND_EXPIRED", "RESULT_REJECTED"]);
const REVOKED_CONNECTION_CODES = new Set(["DEVICE_REVOKED", "UNAUTHORIZED"]);
function recordDeliveryFailure(runtime, entry, code) {
  const failures = runtime.deliveryFailures ||= [];
  failures.push({commandId: entry.payload.id, code, at: Date.now(), actionReplayed: false});
  if (failures.length > 32) failures.shift();
}
function pauseRevokedConnection(runtime, code) {
  runtime.paused = true;
  runtime.error = `${code}: connection paused; pair again or replace its credential before enabling control.`;
  stopConnection(runtime);
}
async function request(current, path, data) {
  const runtime = current.runtime;
  const urls = [...new Set(current.urls || [current.url])];
  const preferred = runtime ? runtime.endpoint : lastEndpoint;
  if (urls.includes(preferred)) urls.sort((a, b) => Number(b === preferred) - Number(a === preferred));
  let failure;
  for (const endpoint of urls) {
    if (!sessionCurrent(current)) throw Error("Connection disabled or changed");
    const controller = new AbortController(); activeRequests.add(controller); runtime?.requests.add(controller);
    const timer = setTimeout(() => controller.abort(), (data.waitMs || 0) + 5000);
    try {
      const response = await fetch(validateBridgeOrigin(endpoint) + path, {
        method: "POST", headers: {Authorization: "Bearer " + current.token, "Content-Type": "application/json"},
        body: JSON.stringify(data), signal: controller.signal, cache: "no-store"
      });
      if (!response.ok) {
        let body;
        try { body = await response.json(); } catch (_) {}
        const code = body?.code || body?.error?.code;
        // Unknown/legacy errors remain retryable. Only an explicit protocol
        // rejection can discard a report; never trust arbitrary error text.
        const revoked = response.status >= 400 && response.status < 500 && REVOKED_CONNECTION_CODES.has(code);
        const terminal = path === "/api/result" && response.status >= 400 && response.status < 500 && TERMINAL_RESULT_CODES.has(code);
        throw Object.assign(Error(`Bridge HTTP ${response.status}${revoked || terminal ? ": " + code : ""}`),
          {code: revoked || terminal ? code : undefined, revoked, terminal});
      }
      const reply = await response.json();
      if (!sessionCurrent(current)) throw Error("Connection disabled or changed");
      if (runtime) runtime.endpoint = endpoint; else lastEndpoint = endpoint;
      return reply;
    } catch (error) { failure = error; if (error.revoked || error.terminal || !sessionCurrent(current)) throw error; }
    finally { clearTimeout(timer); activeRequests.delete(controller); runtime?.requests.delete(controller); }
  }
  throw failure || Error("No reachable broker");
}
async function sendResults(runtime) {
  const queue = runtime.results;
  let backoff = 250;
  while (runtime.active) {
    if (!queue.length) { await waitForTransport(); continue; }
    const entry = queue[0];
    if (!authorized(entry.current)) {
      queue.shift(); finishOutstanding(entry.current); notifyTransport(); continue;
    }
    try {
      // Each broker has its own reporter. An unreachable service never blocks
      // completion reports for other services, and actions are never retried.
      await request(entry.current, "/api/result", entry.payload);
      if (queue[0] === entry) { queue.shift(); finishOutstanding(entry.current); }
      backoff = 250; notifyTransport();
    } catch (error) {
      if (!authorized(entry.current)) continue;
      if (error.revoked || error.terminal) {
        recordDeliveryFailure(runtime, entry, error.code);
        if (error.revoked) { pauseRevokedConnection(runtime, error.code); break; }
        if (queue[0] === entry) { queue.shift(); finishOutstanding(entry.current); }
        backoff = 250; notifyTransport();
        continue;
      }
      runtime.error = error.message; await delay(backoff); backoff = Math.min(5000, backoff * 2);
    }
  }
}
async function pollConnection(runtime) {
  let backoff = 250, firstPoll = true;
  const current = {...runtime.profile, connectionId: runtime.profile.id, runtime};
  while (runtime.active) {
    if (runtime.outstanding >= MAX_OUTSTANDING) { await waitForTransport(); continue; }
    try {
      const reply = await request(current, "/api/poll", {device: current.device, version: browser.runtime.getManifest().version, waitMs: firstPoll ? 0 : 20000});
      if (!authorized(current)) break;
      firstPoll = false; runtime.connected = true; runtime.error = ""; backoff = 250;
      if (reply.command) scheduleCommand(reply.command, current);
    } catch (error) {
      runtime.connected = false;
      if (runtime.active && error.revoked) { pauseRevokedConnection(runtime, error.code); break; }
      if (runtime.active) { runtime.error = error.message; await delay(backoff); backoff = Math.min(5000, backoff * 2); }
      firstPoll = true;
    }
  }
}
function stopConnection(runtime) {
  runtime.active = false; runtime.connected = false;
  for (const controller of runtime.requests) controller.abort();
  // Already executing actions cannot be undone. Their late results are
  // discarded and never sent to a replacement connection or credential.
  for (const entry of runtime.results) finishOutstanding(entry.current);
  runtime.results.length = 0;
  notifyTransport();
}
function syncConnections() {
  let profiles;
  try { profiles = profilesFor(config); lastError = ""; }
  catch (error) { profiles = []; lastError = error.message; }
  const selected = new Map(profiles.filter(profile => config.enabled === true && profile.enabled).map(profile => [profile.id, profile]));
  for (const [id, runtime] of connectionRuntimes) {
    const profile = selected.get(id);
    const fingerprint = profile ? JSON.stringify({url: profile.url, urls: profile.urls, token: profile.token, device: profile.device}) : null;
    if (!profile || fingerprint !== runtime.fingerprint) { stopConnection(runtime); connectionRuntimes.delete(id); }
    else runtime.profile = profile;
  }
  for (const [id, profile] of selected) {
    if (connectionRuntimes.has(id)) continue;
    const runtime = {profile, fingerprint: JSON.stringify({url: profile.url, urls: profile.urls, token: profile.token, device: profile.device}), active: true,
      connected: false, error: "", endpoint: "", requests: new Set(), results: [], outstanding: 0};
    connectionRuntimes.set(id, runtime);
    sendResults(runtime); pollConnection(runtime);
  }
  connected = [...connectionRuntimes.values()].some(runtime => runtime.connected);
  notifyTransport();
}
async function loop() {
  const initialGeneration = generation;
  const initial = await browser.storage.local.get(["connections", "url", "urls", "token", "device", "enabled"]);
  // Preserve a storage change occurring while the initial read was pending.
  if (initialGeneration === generation) config = initial;
  else config = {...initial, ...config};
  syncConnections();
}
browser.storage.onChanged.addListener((changes, area) => {
  if (area !== "local") return;
  const keys = ["connections", "url", "urls", "token", "device", "enabled"];
  if (!keys.some(key => key in changes)) return;
  for (const key of keys) if (key in changes) config[key] = changes[key].newValue;
  generation++;
  // Legacy scheduler clients are invalidated globally. Real connection workers
  // retain their own identity and only changed/removed profiles are aborted.
  for (const controller of activeRequests) {
    if (![...connectionRuntimes.values()].some(runtime => runtime.requests.has(controller))) controller.abort();
  }
  syncConnections();
});
browser.runtime.onMessage.addListener(message => {
  if (message.type !== "status") return undefined;
  let profiles = [];
  try { profiles = profilesFor(config); } catch (_) {}
  const statuses = profiles.map(profile => {
    const runtime = connectionRuntimes.get(profile.id);
    const status = typeof bridgeConnectionStatus === "function" ? bridgeConnectionStatus(profile, runtime) :
      {id: profile.id, name: profile.name, url: profile.url, device: profile.device, enabled: profile.enabled, connected: !!runtime?.connected, error: runtime?.error || "", endpoint: runtime?.endpoint || ""};
    return {...status, paused: !!runtime?.paused, deliveryFailures: runtime?.deliveryFailures || []};
  });
  const online = statuses.find(status => status.connected);
  return Promise.resolve({connected: !!online, error: lastError || statuses.find(status => status.error)?.error || "", endpoint: online?.endpoint || "", enabled: config.enabled === true, connections: statuses});
});
browser.browserAction.onClicked.addListener(() => browser.runtime.openOptionsPage());
browser.runtime.onInstalled.addListener(details => { if (details.reason === "install") browser.runtime.openOptionsPage(); });
loop();
