// Wright's side in the browser. It opens tabs for Wright and passes on what Wright's
// programs on this computer say to them, over native messaging.
//
// Which websites may be read or used is decided in Wright, before anything is sent
// here. This side makes sure of three things of its own: only tabs that Wright opened,
// or that those opened, are ever touched; "Stop" ends everything at once; and nothing
// is attached any longer when the program that asked for it has gone.

const HOST = "dev.wright.browser";
const RETRY_MINUTES = 0.5;

let port = null;
let problem = "";
// Kept over a restart of the browser: whoever stopped Wright turns it on again.
let paused = false;
const ready = chrome.storage.local.get("paused").then((kept) => { paused = Boolean(kept.paused); showState(); });
const owners = new Map(); // tab id -> client that uses the tab
const groups = new Map(); // client -> id of its tab group

// Connection ------------------------------------------------------------------

function connect() {
  if (port) return;
  const opened = chrome.runtime.connectNative(HOST);
  port = opened;
  problem = "";
  opened.onMessage.addListener((message) => receive(message));
  opened.onDisconnect.addListener(() => {
    if (port !== opened) return;
    port = null;
    problem = chrome.runtime.lastError?.message ?? "";
    for (const client of new Set(owners.values())) release(client);
    showState();
  });
  const brands = navigator.userAgentData?.brands ?? [];
  const brand = brands.find(({ brand: name }) => !/not.?a.?brand|^chromium$/i.test(name.replace(/[^\w ]/g, "")));
  send({ hello: { version: chrome.runtime.getManifest().version, browser: brand?.brand ?? "Chromium" } });
  showState();
}

function send(message) {
  try { port?.postMessage(message); } catch { /* the port has just closed; onDisconnect tidies up */ }
}

async function receive({ client, id, method, params, gone }) {
  if (gone) return release(client);
  await ready;
  try {
    if (paused) throw new Error("PAUSED");
    const action = ACTIONS[method];
    if (!action) throw new Error(`Unknown request ${method}`);
    send({ client, id, result: (await action(client, params ?? {})) ?? {} });
  } catch (error) {
    send({ client, id, error: error?.message ?? String(error) });
  }
}

const ACTIONS = {
  hello: () => ({}),
  open: openTab,
  close: async (client, { tab }) => {
    own(client, tab);
    await chrome.tabs.remove(tab);
  },
  command: (client, { tab, session, method, params }) => {
    own(client, tab);
    const target = session ? { tabId: tab, sessionId: session } : { tabId: tab };
    return chrome.debugger.sendCommand(target, method, params ?? {});
  },
  reload: () => { setTimeout(() => chrome.runtime.reload(), 100); },
};

function own(client, tab) {
  if (owners.get(tab) !== client) throw new Error("This tab is not open for Wright any more");
}

// Tabs ------------------------------------------------------------------------

async function openTab(client) {
  const windows = await chrome.windows.getAll({ windowTypes: ["normal"] });
  const known = groups.get(client);
  const group = known === undefined ? null : await chrome.tabGroups.get(known).catch(() => null);
  let tab;
  if (group) tab = await chrome.tabs.create({ url: "about:blank", active: false, windowId: group.windowId });
  else if (windows.length) {
    const last = await chrome.windows.getLastFocused({ windowTypes: ["normal"] }).catch(() => windows[0]);
    tab = await chrome.tabs.create({ url: "about:blank", active: false, windowId: last.id });
  } else tab = (await chrome.windows.create({ url: "about:blank", focused: false })).tabs[0];
  return { tab: tab.id, target: await take(client, tab.id) };
}

/** Attach to a tab and put it where the person sees that it is Wright's. */
async function take(client, tab) {
  owners.set(tab, client);
  try {
    await chrome.debugger.attach({ tabId: tab }, "1.3");
    // A tab in the background draws nothing and would never be ready for a click.
    await chrome.debugger.sendCommand({ tabId: tab }, "Emulation.setFocusEmulationEnabled", { enabled: true });
    const { targetInfo } = await chrome.debugger.sendCommand({ tabId: tab }, "Target.getTargetInfo");
    await label(client, tab).catch(() => {});
    showState();
    return targetInfo;
  } catch (error) {
    owners.delete(tab);
    throw error;
  }
}

async function label(client, tab) {
  const known = groups.get(client);
  try {
    if (known !== undefined) { await chrome.tabs.group({ tabIds: tab, groupId: known }); return; }
  } catch { /* the person closed or dissolved the group */ }
  const group = await chrome.tabs.group({ tabIds: tab });
  groups.set(client, group);
  await chrome.tabGroups.update(group, { title: "Wright", color: "blue" });
}

// Not tabs.onCreated: for a link without an opener it names the tab in front, which is the person's.
chrome.webNavigation.onCreatedNavigationTarget.addListener(async ({ sourceTabId, tabId }) => {
  const client = owners.get(sourceTabId);
  if (client === undefined || paused || owners.has(tabId)) return;
  try {
    const target = await take(client, tabId);
    send({ client, event: "opened", tab: tabId, target });
  } catch { /* closed again, or a page of the browser's own */ }
});

chrome.tabs.onUpdated.addListener((tab, change) => {
  if (change.url && owners.has(tab)) send({ client: owners.get(tab), event: "address", tab, url: change.url });
});

chrome.debugger.onEvent.addListener((source, method, params) => {
  const client = owners.get(source.tabId);
  if (client !== undefined) send({ client, event: "page", tab: source.tabId, session: source.sessionId, method, params });
});

chrome.debugger.onDetach.addListener(({ tabId }, reason) => {
  const client = owners.get(tabId);
  if (client === undefined) return;
  // "Cancel" on the browser's own bar about debugging means the same as our Stop.
  if (reason === "canceled_by_user") { stop(); return; }
  owners.delete(tabId);
  send({ client, event: "closed", tab: tabId });
  showState();
});

/** Let go of a client's tabs. They stay open: the person may want to go on in them. */
function release(client) {
  for (const [tab, owner] of [...owners]) {
    if (owner !== client) continue;
    owners.delete(tab);
    chrome.debugger.detach({ tabId: tab }).catch(() => {});
    chrome.tabs.ungroup(tab).catch(() => {});
  }
  groups.delete(client);
  showState();
}

// The person's switch ----------------------------------------------------------

function pause(value) {
  paused = value;
  chrome.storage.local.set({ paused });
}

function stop() {
  pause(true);
  for (const client of new Set(owners.values())) {
    send({ client, event: "stopped" });
    release(client);
  }
  showState();
}

function showState() {
  const text = paused ? "II" : owners.size ? "●" : "";
  chrome.action.setBadgeText({ text });
  chrome.action.setBadgeBackgroundColor({ color: paused ? "#8a8a8a" : "#2f6feb" });
}

chrome.runtime.onMessage.addListener((message, _sender, answer) => {
  ready.then(() => {
    if (message === "stop") stop();
    if (message === "resume") { pause(false); showState(); }
    connect();
    return Promise.all([...owners.keys()].map((id) => chrome.tabs.get(id).catch(() => null)));
  }).then((tabs) => answer({
    connected: Boolean(port), problem, paused,
    tabs: tabs.filter(Boolean).map(({ id, title, url }) => ({ id, title, url })),
  }));
  return true;
});

chrome.alarms.create("connect", { periodInMinutes: RETRY_MINUTES });
chrome.alarms.onAlarm.addListener(connect);
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
connect();
