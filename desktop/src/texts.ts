const EN = {
  starting: "Starting Wright…",
  failed: "Wright did not start",
  failed_help: "This is what it said:",
  retry: "Try again",
  open_folder: "Open Folder…",
  first_folder: "Choose the folder of a project to begin with",
  open: "Open",
  file: "File", edit: "Edit", view: "View", window: "Window", help: "Help",
  notifications: "Notifications",
  global_shortcut: "Show Wright from Anywhere",
  show: "Open Wright",
  quit: "Quit Wright",
  documentation: "Documentation",
  quit_working: "Wright is still working on {count} session(s)",
  quit_detail: "It can go on in the background. The next time you open Wright, you find it there.",
  quit_detail_stop: "If you quit now, what it is doing stops. The conversation is saved.",
  go_on: "Keep Working",
  stop: "Stop and Quit",
  cancel: "Cancel",
  state_working: "Working", state_waiting: "Needs your answer", state_queued: "Queued",
  nothing_runs: "Nothing is running",
  untitled: "New session",
  folder_failed: "The folder could not be opened",
};

const ZH: typeof EN = {
  starting: "正在启动 Wright…",
  failed: "Wright 没能启动",
  failed_help: "它给出的信息：",
  retry: "重试",
  open_folder: "打开文件夹…",
  first_folder: "选一个项目文件夹开始",
  open: "打开",
  file: "文件", edit: "编辑", view: "显示", window: "窗口", help: "帮助",
  notifications: "通知",
  global_shortcut: "全局快捷键",
  show: "打开 Wright",
  quit: "退出 Wright",
  documentation: "使用文档",
  quit_working: "Wright 还有 {count} 个会话在工作",
  quit_detail: "可以让它在后台继续，下次打开 Wright 就能看到。",
  quit_detail_stop: "现在退出会中断正在做的事。对话会保存。",
  go_on: "后台继续",
  stop: "停止并退出",
  cancel: "取消",
  state_working: "工作中", state_waiting: "等你回答", state_queued: "排队中",
  nothing_runs: "没有正在进行的工作",
  untitled: "新会话",
  folder_failed: "没能打开这个文件夹",
};

export type Text = keyof typeof EN;
let table = EN;

export function setLanguage(language: string): void { table = language.toLowerCase().startsWith("zh") ? ZH : EN; }

export function text(key: Text, values: Record<string, string | number> = {}): string {
  return table[key].replace(/\{(\w+)\}/g, (whole, name: string) => String(values[name] ?? whole));
}
