const said = new URLSearchParams(location.search);
const put = (id, name) => { document.getElementById(id).textContent = said.get(name) ?? ""; };
put("starting-text", "starting");
if (said.has("failed")) {
  put("failed-title", "failed");
  put("failed-help", "help");
  put("output", "output");
  put("retry", "retry");
  document.getElementById("starting").hidden = true;
  document.getElementById("failed").hidden = false;
  document.getElementById("retry").addEventListener("click", () => window.wrightDesktop.retry());
}
