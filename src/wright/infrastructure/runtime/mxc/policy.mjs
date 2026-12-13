export const desktop = {
  // Console tools importing USER32 need initialization on the isolated desktop.
  containment: {
    type: "processcontainer",
    config: { ui: { isolation: "container", desktopSystemControl: false, systemSettings: "none", ime: false } },
  },
  ui: { disable: false, clipboard: "none", allowInputInjection: false },
};
