const WORDS = {
  en: {
    connected: "Connected", apart: "Not connected", paused: "Paused",
    idle: "Wright asks you before it uses a website.",
    using: "Wright is using these tabs:",
    setup: "Run this in a terminal, then open this again: ",
    stopped: "Wright cannot use this browser until you turn it on again.",
    stop: "Stop", resume: "Turn on again",
  },
  zh: {
    connected: "已连接", apart: "未连接", paused: "已暂停",
    idle: "Wright 使用每个网站前都会先问你。",
    using: "Wright 正在使用这些标签页：",
    setup: "在终端运行这条命令，再重新打开这里：",
    stopped: "在你重新开启之前，Wright 不能使用这个浏览器。",
    stop: "停止", resume: "重新开启",
  },
}[chrome.i18n.getUILanguage().startsWith("zh") ? "zh" : "en"];

const find = (id) => document.getElementById(id);

function show({ connected, paused, tabs }) {
  find("state").textContent = paused ? WORDS.paused : connected ? WORDS.connected : WORDS.apart;
  const note = find("note");
  note.textContent = paused ? WORDS.stopped : !connected ? WORDS.setup : tabs.length ? WORDS.using : WORDS.idle;
  if (!paused && !connected) {
    const command = document.createElement("code");
    command.textContent = "wright browser setup";
    note.append(command);
  }
  find("tabs").replaceChildren(...tabs.map(({ id, title, url }) => {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.textContent = title || url;
    button.title = url;
    button.onclick = () => chrome.tabs.update(id, { active: true });
    item.append(button);
    return item;
  }));
  const button = find("switch");
  button.hidden = !paused && !connected;
  button.textContent = paused ? WORDS.resume : WORDS.stop;
  button.onclick = () => ask(paused ? "resume" : "stop");
}

const ask = (message) => chrome.runtime.sendMessage(message).then(show);
ask("state");
