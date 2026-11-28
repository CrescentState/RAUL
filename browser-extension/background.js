import {execute} from "./control.js";

let running = false;
let generation = 0;
let connectionAbort;
const state = chrome.storage.session.get(["session", "created"]).then(async saved => {
  const value = {session: saved.session || crypto.randomUUID(), created: saved.created || {}};
  await chrome.storage.session.set(value);
  return value;
});
chrome.windows.onCreated.addListener(async window => {
  const value = await state;
  value.created[window.id] = Date.now();
  await chrome.storage.session.set({created: value.created});
});
chrome.windows.onRemoved.addListener(async id => {
  const value = await state;
  delete value.created[id];
  await chrome.storage.session.set({created: value.created});
});
chrome.action.onClicked.addListener(() => chrome.runtime.openOptionsPage());

async function post(path, body, token) {
  const response = await fetch(`http://127.0.0.1:8765${path}`, {
    method: "POST", headers: {"Content-Type": "application/json", Authorization: `Bearer ${token}`},
    body: JSON.stringify(body), signal: AbortSignal.any([
      connectionAbort.signal, AbortSignal.timeout(28000)
    ])
  });
  if (!response.ok) throw new Error(`RAUL bridge HTTP ${response.status}`);
  return response.json();
}
async function connect() {
  if (running) return;
  running = true;
  const started = generation;
  let refresh = false;
  connectionAbort = new AbortController();
  try {
    const saved = await chrome.storage.local.get(["token", "browser", "profile", "profileId"]);
    let settings;
    try {
      const profileId = saved.profileId || crypto.randomUUID();
      if (!saved.profileId) await chrome.storage.local.set({profileId});
      const native = await chrome.runtime.sendNativeMessage("org.raul.browser", {action: "connect", profileId});
      if (native.error || !native.token || !native.browser) throw new Error(native.error || "Invalid connector reply");
      settings = {...native, profile: native.profile || "Unnamed profile"};
    } catch (error) {
      // Compatibility for previously paired development installs; no token entry is required by setup.
      if (!saved.token || !saved.browser || !saved.profile) throw error;
      settings = saved;
    }
    const value = await state;
    const connectedAt = Date.now();
    while (started === generation && Date.now() - connectedAt < 60000) {
      const command = await post("/poll", {browser: settings.browser, profile: settings.profile, profile_id: settings.profile_id || "",
        session: value.session}, settings.token);
      await chrome.storage.session.get("session"); // Reset the MV3 idle timer after each poll.
      if (!command.id) continue;
      let result;
      try { result = await execute(chrome, command, value.created); }
      catch (error) { result = {error: String(error.message || error)}; }
      // Never retry a command after executing it: a lost reply means uncertain outcome.
      await post("/result", {id: command.id, session: value.session, result}, settings.token);
    }
    refresh = true;
  } catch (error) {
    console.warn("RAUL connection paused:", String(error.message || error));
  } finally {
    running = false;
    if (started !== generation || refresh) connect();
  }
}
chrome.alarms.create("raul-connect", {periodInMinutes: 0.5});
chrome.alarms.onAlarm.addListener(connect);
chrome.storage.onChanged.addListener((_changes, area) => {
  if (area === "local") {
    generation++;
    if (running) connectionAbort.abort();
    else connect();
  }
});
connect();
