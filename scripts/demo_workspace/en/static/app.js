const $ = (selector) => document.querySelector(selector);

async function api(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Request failed");
  return data;
}

function money(value) {
  return `$ ${value}`;
}

async function refresh() {
  const [entries, summary] = await Promise.all([api("/api/entries"), api("/api/summary")]);

  $("#balance").textContent = money(summary.balance);

  const categories = $("#categories");
  categories.replaceChildren(
    ...Object.entries(summary.by_category).map(([name, total]) => {
      const li = document.createElement("li");
      li.innerHTML = `<span></span><span class="num"></span>`;
      li.children[0].textContent = name;
      li.children[1].textContent = money(total);
      return li;
    }),
  );

  const rows = $("#entries");
  rows.replaceChildren(
    ...entries
      .slice()
      .reverse()
      .map((entry) => {
        const tr = document.createElement("tr");
        const sign = entry.kind === "income" ? "+" : "-";
        tr.innerHTML = `<td></td><td></td><td></td><td class="num ${entry.kind}"></td><td><button class="link" title="Delete">×</button></td>`;
        tr.children[0].textContent = entry.date;
        tr.children[1].textContent = entry.category;
        tr.children[2].textContent = entry.note;
        tr.children[3].textContent = `${sign}${entry.amount}`;
        tr.querySelector("button").addEventListener("click", async () => {
          await api(`/api/entries/${entry.id}`, { method: "DELETE" });
          refresh();
        });
        return tr;
      }),
  );
}

$("#entry-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  const error = $("#form-error");
  error.hidden = true;
  try {
    await api("/api/entries", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(new FormData(form))),
    });
    form.reset();
    form.date.valueAsDate = new Date();
    refresh();
  } catch (err) {
    error.textContent = err.message;
    error.hidden = false;
  }
});

$("#entry-form").date.valueAsDate = new Date();
refresh();
