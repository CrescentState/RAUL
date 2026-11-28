import test from "node:test";
import assert from "node:assert/strict";
import {execute} from "../../browser-extension/control.js";

const tab = (id, extra={}) => ({id, windowId: 1, title: `Tab ${id}`, url: `https://example.com/${id}`,
  active: false, pinned: false, ...extra});
function fakeBrowser(initial) {
  const tabs = new Map(initial.map(t => [t.id, {...t}]));
  const removed = [];
  return {tabs, removed, api: {
    tabs: {
      async get(id) { if (!tabs.has(id)) throw new Error("Missing tab"); return {...tabs.get(id)}; },
      async remove(id) { removed.push(id); tabs.delete(id); }
    },
    windows: {async getAll() {return [{id: 1, focused: true, tabs: [...tabs.values()]}];}}
  }};
}

test("inventory includes tab metadata and window creation order", async () => {
  const fake = fakeBrowser([tab(1, {pinned: true})]);
  const result = await execute(fake.api, {action: "list"}, {1: 123});
  assert.equal(result.windows[0].createdAt, 123);
  assert.equal(result.windows[0].tabs[0].pinned, true);
  assert.equal(result.windows[0].tabs[0].title, "Tab 1");
});

test("exact subset closes and newly created tabs survive", async () => {
  const fake = fakeBrowser([tab(1), tab(2), tab(3)]);
  const result = await execute(fake.api, {action: "close", tabs: [tab(1), tab(2)]}, {});
  assert.deepEqual(result, {closed: [1, 2], failed: []});
  assert.ok(fake.tabs.has(3));
});

for (const change of [{windowId: 2}, {url: "https://other.com"}, {title: "Changed"}, {pinned: true}]) {
  test(`changed target refuses entire selection: ${JSON.stringify(change)}`, async () => {
    const fake = fakeBrowser([tab(1), tab(2, change)]);
    await assert.rejects(execute(fake.api, {action: "close", tabs: [tab(1), tab(2)]}, {}), /changed/);
    assert.deepEqual(fake.removed, []);
  });
}

test("missing tab refuses entire selection", async () => {
  const fake = fakeBrowser([tab(1)]);
  await assert.rejects(execute(fake.api, {action: "close", tabs: [tab(1), tab(2)]}, {}), /Missing/);
  assert.deepEqual(fake.removed, []);
});

test("partial removal failures report exact successes and failures", async () => {
  const fake = fakeBrowser([tab(1), tab(2)]);
  fake.api.tabs.remove = async id => {if (id === 2) throw new Error("Cannot close"); fake.removed.push(id);};
  const result = await execute(fake.api, {action: "close", tabs: [tab(1), tab(2)]}, {});
  assert.deepEqual(result.closed, [1]);
  assert.deepEqual(result.failed, [{id: 2, error: "Cannot close"}]);
});

test("tab moved after initial validation is not closed", async () => {
  const fake = fakeBrowser([tab(1), tab(2)]);
  fake.api.tabs.remove = async id => {
    fake.removed.push(id);
    fake.tabs.get(2).windowId = 99;
  };
  const result = await execute(fake.api, {action: "close", tabs: [tab(1), tab(2)]}, {});
  assert.deepEqual(result.closed, [1]);
  assert.equal(result.failed[0].id, 2);
  assert.deepEqual(fake.removed, [1]);
});

test("invalid commands do not touch tabs", async () => {
  const fake = fakeBrowser([tab(1)]);
  await assert.rejects(execute(fake.api, {action: "close", tabs: []}, {}), /Invalid/);
  await assert.rejects(execute(fake.api, {action: "delete-everything"}, {}), /Invalid/);
  assert.deepEqual(fake.removed, []);
});

test("saving pairing settings reconnects without reloading the extension", async () => {
  const changed = [];
  let settings = {}, deliveries = 0, resolveResult;
  const resultSent = new Promise(resolve => { resolveResult = resolve; });
  const event = () => ({addListener() {}});
  globalThis.chrome = {
    storage: {
      local: {async get() {return {...settings};}},
      session: {async get() {return {};}, async set() {}},
      onChanged: {addListener(listener) {changed.push(listener);}}
    },
    windows: {onCreated: event(), onRemoved: event(), async getAll() {return [];}},
    action: {onClicked: event()}, alarms: {create() {}, onAlarm: event()},
    runtime: {reload() {throw new Error("Do not reload after pairing");}}
  };
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    if (url.endsWith("/result")) {
      assert.deepEqual(JSON.parse(options.body).result, {windows: []});
      resolveResult();
      return {ok: true, async json() {return {};}};
    }
    assert.equal(options.headers.Authorization, "Bearer private-token");
    if (deliveries++ === 0) return {ok: true, async json() {return {id: "one", action: "list"};}};
    return new Promise((_resolve, reject) => {
      options.signal.addEventListener("abort", () => reject(new Error("Stopped")), {once: true});
    });
  };
  try {
    await import("../../browser-extension/background.js");
    await new Promise(resolve => setImmediate(resolve));
    settings = {token: "private-token", browser: "Brave", profile: "Test"};
    changed[0]({}, "local");
    await resultSent;
    settings = {};
    changed[0]({}, "local");
    await new Promise(resolve => setImmediate(resolve));
  } finally {
    globalThis.fetch = originalFetch;
    delete globalThis.chrome;
  }
});

test("incognito windows are excluded even if the browser API returns them", async () => {
  const fake = fakeBrowser([tab(1)]);
  fake.api.windows.getAll = async () => [
    {id: 1, focused: false, incognito: false, tabs: [tab(1)]},
    {id: 2, focused: true, incognito: true, tabs: [tab(2, {windowId: 2})]}
  ];
  const result = await execute(fake.api, {action: "list"}, {});
  assert.deepEqual(result.windows.map(window => window.id), [1]);
});
