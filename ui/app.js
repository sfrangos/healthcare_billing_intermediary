let session = "";
const IDLE_MS = 15 * 60_000;
let lastActivity = Date.now();
let lastContact = lastActivity;
let checking = false;
let visibilitySeq = 0;
let recheckNeeded = false;

const PAGE_SIZE = 200;
const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const whole = new Intl.NumberFormat("en-US");
const $ = (id) => document.getElementById(id);

let results = null;
let showingSample = false;
let view = "claims";
let patient = null; // Set while the claims list shows one patient
let historyClaim = null;

const asText = (value) => {
  if (value === null || value === undefined || value === "") return "Missing";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
};
const plural = (count, one, many = `${one}s`) => `${whole.format(count)} ${count === 1 ? one : many}`;

const text = (field) => ({ value: (row) => asText(row[field]) });
const amount = (field) => ({ value: (row) => money.format(row[field]), className: "number" });
const balance = (field) => ({
  value: (row) => row[field] < 0 ? `${money.format(-row[field])} credit` : money.format(row[field]),
  className: "number",
});
const number = (field) => ({ value: (row) => whole.format(row[field]), className: "number" });
const code = (field) => ({ value: (row) => asText(row[field]), className: "code" });

const totalColumns = [
  ["Claims", number("claims")],
  ["Charged", amount("charged")],
  ["Adjustments", amount("adjustments")],
  ["Write-offs", amount("write_offs")],
  ["Net charge", amount("net_charged")],
  ["Gross paid", amount("paid")],
  ["Refunds", amount("refunded")],
  ["Net paid", amount("net_paid")],
  ["Credits", amount("credits")],
  ["Balance", balance("remaining")],
];

function balanceDifference(row) {
  if (row.balance_difference) {
    return element("span", `${money.format(Math.abs(row.balance_difference))} difference`, "flag");
  }
}

function visibleClaims() {
  return patient ? results.claims.filter((claim) => claim.patient_index === patient.patient_index) : results.claims;
}

function visibleTransactions() {
  const claims = historyClaim ? [historyClaim] : results.claims;
  return claims.flatMap((claim) => claim.payment_history.map((entry) => ({
    ...entry,
    record_id: claim.record_id,
    internal_billing_id: claim.internal_billing_id,
    patient_name: claim.patient_name,
  })));
}

function activity(entry) {
  if (entry.opening_balance) return `Opening balance · ${entry.kind}`;
  const correction = entry.kind === "Payment" ? entry.amount < 0 : entry.amount > 0;
  return correction ? `${entry.kind} correction` : entry.kind;
}

const views = {
  claims: {
    label: "Claims",
    tables: [{
      rows: visibleClaims,
      columns: [
        ["Claim", { ...code("record_id"), extra: (row) => row.has_rejected_update && flag() }],
        ["History", {
          value: (row) => plural(row.payment_history.length, "transaction"),
          open: (row) => openView("transactions", null, row),
        }],
        ["Patient", text("patient_name")],
        ["Patient ID", code("patient_id")],
        ["Service date", code("service_date")],
        ["Service", text("service_description")],
        ["Payer", text("insurance_provider")],
        ["Status", text("payment_status")],
        ["Charged", amount("charge_amount")],
        ["Adjustment", amount("adjustment_amount")],
        ["Write-off", amount("write_off_amount")],
        ["Net charge", amount("net_charge")],
        ["Insurer paid", amount("insurance_paid")],
        ["Patient paid", amount("patient_paid")],
        ["Insurer refund", amount("insurance_refund")],
        ["Patient refund", amount("patient_refund")],
        ["Net paid", amount("net_paid")],
        ["Calculated credit", amount("credit")],
        ["Reported balance", { ...balance("remaining_balance"), extra: balanceDifference }],
      ],
    }],
  },
  transactions: {
    label: "Transactions",
    tables: [{
      rows: visibleTransactions,
      columns: [
        ["Claim", code("record_id")],
        ["Patient", text("patient_name")],
        ["Version", number("record_version")],
        ["Payer", text("payer")],
        ["Activity", { value: activity }],
        ["Method", code("payment_method")],
        ["Cash change", amount("amount")],
        ["Date", code("transaction_date")],
        ["Reference", { ...text("reference"), className: "reference" }],
        ["Source file", text("source_file")],
        ["Transaction ID", code("transaction_id")],
        ["Billing ID", code("internal_billing_id")],
      ],
    }],
  },
  patients: {
    label: "Patients",
    tables: [{
      rows: () => results.patients,
      columns: [
        ["Patient", { value: (row) => asText(row.patient_name), open: (row) => openView("claims", row) }],
        ["Patient ID", code("patient_id")],
        ["Date of birth", code("date_of_birth")],
        ["Claims", number("total_claims")],
        ["Charged", amount("total_charged")],
        ["Adjustments", amount("total_adjustments")],
        ["Write-offs", amount("total_write_offs")],
        ["Net charge", amount("total_net_charged")],
        ["Gross paid", amount("total_paid")],
        ["Refunds", amount("total_refunded")],
        ["Net paid", amount("total_net_paid")],
        ["Credits", amount("total_credits")],
        ["Balance", balance("total_remaining")],
      ],
    }],
  },
  totals: {
    label: "Payers and providers",
    tables: [
      { title: "Payers", rows: () => results.by_payer, columns: [["Payer", text("insurance_provider")], ...totalColumns] },
      { title: "Providers", rows: () => results.by_provider, columns: [["Provider", text("provider_name")], ...totalColumns] },
    ],
  },
  rejected: {
    label: "Rejected",
    tables: [{
      rows: () => results.rejected,
      columns: [
        ["Record", code("record_id")],
        ["Patient", text("patient_name")],
        ["Why it was rejected", { value: (row) => row.errors.join(" "), list: (row) => row.errors }],
        ["File", text("source_file")],
      ],
    }],
  },
};

// Values come from the providers' files, so they are always added as text and never as HTML.
function element(tag, content, className) {
  const node = document.createElement(tag);
  if (content !== undefined) node.textContent = content;
  if (className) node.className = className;
  return node;
}

function flag() {
  return element("span", "Latest update rejected", "flag");
}

function cell(row, column) {
  const node = element("td", undefined, column.className);
  if (column.list) {
    const list = element("ul");
    list.append(...column.list(row).map((item) => element("li", item)));
    node.append(list);
  } else if (column.open) {
    const button = element("button", column.value(row), "link");
    button.type = "button";
    button.addEventListener("click", () => column.open(row));
    node.append(button);
  } else {
    node.append(column.value(row));
  }
  const extra = column.extra?.(row);
  if (extra) node.append(extra);
  return node;
}

function table(columns, rows) {
  const node = element("table");
  const head = element("tr");
  for (const [label, column] of columns) {
    const th = element("th", label, column.className);
    th.scope = "col";
    head.append(th);
  }
  node.createTHead().append(head);
  const body = node.createTBody();
  for (const row of rows) {
    const line = element("tr");
    line.append(...columns.map(([, column]) => cell(row, column)));
    body.append(line);
  }
  const scroll = element("div", undefined, "scroll");
  scroll.append(node);
  return scroll;
}

function pagedTable(columns, rows, title) {
  if (rows.length <= PAGE_SIZE) return table(columns, rows);

  const section = element("div");
  const controls = element("div", undefined, "pagination");
  const previous = element("button", "Previous");
  previous.type = "button";
  const next = element("button", "Next");
  next.type = "button";
  const range = element("span");
  range.setAttribute("role", "status");
  controls.setAttribute("role", "group");
  controls.setAttribute("aria-label", `${title || views[view].label} pages`);
  controls.append(previous, range, next);
  const content = element("div");
  section.append(controls, content);

  function render(start) {
    const end = Math.min(start + PAGE_SIZE, rows.length);
    previous.disabled = start === 0;
    next.disabled = end === rows.length;
    previous.onclick = () => render(start - PAGE_SIZE);
    next.onclick = () => render(end);
    range.textContent = `${whole.format(start + 1)}–${whole.format(end)} of ${whole.format(rows.length)}`;
    content.replaceChildren(table(columns, rows.slice(start, end)));
  }

  render(0);
  return section;
}

function openView(name, onlyPatient = null, onlyClaim = null) {
  historyClaim = onlyClaim;
  view = name;
  patient = onlyPatient;
  $("search").value = "";
  drawView();
  $("views").querySelector('[aria-pressed="true"]').focus();
}

function drawView() {
  const filter = $("status-filter");
  filter.hidden = view !== "claims";
  if (!filter.hidden) {
    const statuses = new Set(visibleClaims().map((row) => row.payment_status));
    filter.replaceChildren(new Option("All statuses", ""), ...[...statuses].sort().map((s) => new Option(s)));
  }
  const methods = $("method-filter");
  methods.hidden = view !== "transactions";
  if (!methods.hidden) {
    const names = new Set(visibleTransactions().map((row) => asText(row.payment_method)));
    methods.replaceChildren(new Option("All methods", ""), ...[...names].sort().map((s) => new Option(s)));
  }
  const counts = { claims: results.claims.length, patients: results.patients.length, rejected: results.rejected.length };
  $("views").replaceChildren(...Object.entries(views).map(([name, { label }]) => {
    const button = element("button", name in counts ? `${label} (${whole.format(counts[name])})` : label);
    button.type = "button";
    button.setAttribute("aria-pressed", String(name === view));
    button.addEventListener("click", () => openView(name));
    return button;
  }));
  drawTables();
}

function drawTables() {
  const wanted = $("search").value.trim().toLowerCase();
  const status = view === "claims" ? $("status-filter").value : "";
  const method = view === "transactions" ? $("method-filter").value : "";
  let found = 0;
  const parts = [];
  for (const { title, rows, columns } of views[view].tables) {
    const matches = rows().filter((row) =>
      (!status || row.payment_status === status) &&
      (!method || asText(row.payment_method) === method) &&
      columns.some(([, column]) => column.value(row).toLowerCase().includes(wanted)));
    if (!matches.length) continue;
    found += matches.length;
    if (title) parts.push(element("h2", title));
    parts.push(pagedTable(columns, matches, title));
  }
  $("tables").replaceChildren(...parts);

  if (wanted) $("count").textContent = found ? `${plural(found, "match", "matches")} for "${wanted}"` : `Nothing matches "${wanted}".`;
  else if (status) $("count").textContent = `${plural(found, "claim")} with status ${status}${patient ? " for " + asText(patient.patient_name) : ""}.`;
  else if (method) $("count").textContent = `${plural(found, "transaction")} with method ${method}${historyClaim ? " for claim " + asText(historyClaim.record_id) : ""}.`;
  else if (historyClaim) $("count").textContent = `${plural(found, "transaction")} for claim ${asText(historyClaim.record_id)}. Select Transactions to see them all.`;
  else if (patient) $("count").textContent = `Only claims for ${asText(patient.patient_name)}. Select Claims to see them all.`;
  else $("count").textContent = found ? "" : view === "rejected" ? "No rejected records." : "Nothing to show yet.";
}

function drawTotals() {
  const { charged, adjustments, write_offs, net_charged, remaining, paid, refunded, net_paid, credits } = results.totals;
  const { net_from_insurers: insurers, net_from_patients: patients } = results.totals;
  $("owed").textContent = $("still-owed").textContent = money.format(Math.abs(remaining));
  $("balance-label").textContent = remaining < 0 ? "reported credit" : "reported due";
  $("balance-key").textContent = remaining < 0 ? "Reported credit" : "Reported due";
  $("payment-bar").hidden = credits > 0 || remaining < 0 || net_charged <= 0 ||
    results.claims.some((row) => row.balance_difference);
  $("charged").textContent = money.format(charged);
  $("adjustments").textContent = money.format(adjustments);
  $("write-offs").textContent = money.format(write_offs);
  $("net-charged").textContent = money.format(net_charged);
  $("gross-paid").textContent = money.format(paid);
  $("refunded").textContent = money.format(refunded);
  $("net-paid").textContent = money.format(net_paid);
  $("credits").textContent = money.format(credits);
  $("paid-insurers").textContent = money.format(insurers);
  $("paid-patients").textContent = money.format(patients);
  for (const [id, value] of [["bar-insurers", insurers], ["bar-patients", patients], ["bar-owed", remaining]]) {
    $(id).style.flexGrow = Math.max(value, 0);
  }
}

function show(newResults, isSample) {
  results = newResults;
  showingSample = isSample;
  $("sample").textContent = isSample ? "Remove sample billing file" : "Attach sample billing file";
  $("results").hidden = !results;
  $("about").open = !results;
  if (!results) {
    $("tables").replaceChildren();
    $("views").replaceChildren();
    $("count").textContent = "";
    return;
  }
  view = "claims";
  patient = historyClaim = null;
  $("search").value = "";
  drawTotals();
  drawView();
}

function say(message, isProblem = false) {
  $("message").textContent = message;
  $("message").classList.toggle("problem", isProblem);
  $("message").hidden = !message;
}

function lockPage() {
  const token = session;
  session = "";
  results = patient = historyClaim = null;
  $("files").value = "";
  $("results").replaceChildren();
  document.body.hidden = false;
  $("results").hidden = $("drop").hidden = $("lock").hidden = true;
  $("about").hidden = true;
  say("Page locked. Start the billing page again to open a new session.");
  if (token) {
    fetch("api/lock", {
      method: "POST", headers: { Authorization: `Bearer ${token}` }, keepalive: true, redirect: "error",
    }).catch(() => {});
  }
}

async function ask(path, body, headers = {}) {
  let response;
  if (!session) throw new Error("Session locked.");
  try {
    response = await fetch(path, {
      method: body ? "POST" : "GET",
      headers: { Authorization: `Bearer ${session}`, ...headers },
      body: body && JSON.stringify(body),
      redirect: "error",
    });
  } catch {
    throw new Error("The billing page has stopped. Launch it again to start a new session.");
  }
  if (response.status === 403) lockPage();
  const answer = await response.json().catch(() => null);
  if (response.status === 503) {
    lockPage();
    say("Audit unavailable. Changes may already be saved. Stop the server and verify the last batch before restarting.", true);
  }
  if (!session) throw new Error("Session locked.");
  if (path !== "api/session") lastContact = Date.now();
  if (!response.ok) throw new Error(answer?.error || "The billing request could not be completed.");
  if (!answer) throw new Error("The answer was incomplete. Changes may already be saved. Launch the billing page again to check.");
  return answer;
}

async function whileBusy(message, action) {
  if (!session || $("choose").disabled) return;
  $("choose").disabled = $("sample").disabled = true;
  say(message);
  try {
    const result = await action();
    if (session) say(result);
  } catch (error) {
    if (session) say(error.message, true);
  } finally {
    $("choose").disabled = $("sample").disabled = false;
  }
}

function readFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve({ name: file.name, content: reader.result.split(",")[1] ?? "" });
    reader.onerror = () => reject(new Error(`${file.name} could not be read. Choose it again.`));
    reader.readAsDataURL(file);
  });
}

function addFiles(files) {
  if (!files.length) return;
  whileBusy(`Checking ${plural(files.length, "file")}…`, async () => {
    const read = await Promise.all([...files].map(readFile));
    const answer = await ask("api/files", { files: read }).catch((error) => {
      throw new Error(`Could not add the files. ${error.message}`);
    });
    show(answer.results, false);
    const { added } = answer;
    const parts = [
      plural(added.new, "new claim"),
      added.replaced && `${plural(added.replaced, "claim")} updated`,
      added.unchanged && `${whole.format(added.unchanged)} unchanged`,
      added.erroneous && `${plural(added.erroneous, "record")} rejected`,
    ].filter(Boolean);
    return `Added ${plural(added.files, "file")}: ${parts.join(", ")}.`;
  });
}

async function loadOwn() {
  show((await ask("api/results")).results, false);
  return "";
}

$("choose").addEventListener("click", () => $("files").click());
$("files").addEventListener("change", () => {
  addFiles([...$("files").files]);
  $("files").value = "";
});
$("sample").addEventListener("click", () => {
  if (showingSample) return whileBusy("Loading your claims…", loadOwn);
  whileBusy("Checking the sample billing file…", async () => {
    show((await ask("api/sample")).results, true);
    const { claims, rejected } = results;
    return `Attached the sample billing file: ${plural(claims.length, "claim")}, ${plural(rejected.length, "record")} rejected. They are made up, and nothing was saved.`;
  });
});
$("search").addEventListener("input", drawTables);
$("status-filter").addEventListener("change", drawTables);
$("method-filter").addEventListener("change", drawTables);

// The whole window accepts files, so a near miss does not open the file in the browser.
addEventListener("dragover", (event) => {
  event.preventDefault();
  $("drop").classList.add("over");
});
addEventListener("dragleave", (event) => {
  if (!event.relatedTarget) $("drop").classList.remove("over");
});
addEventListener("drop", (event) => {
  event.preventDefault();
  $("drop").classList.remove("over");
  addFiles([...event.dataTransfer.files]);
});

async function checkSession() {
  if (!session) return;
  const now = Date.now();
  if (now - lastActivity >= IDLE_MS) return lockPage();
  if (checking) {
    recheckNeeded = true;
    return;
  }
  if (document.hidden) return;
  checking = true;
  const seq = visibilitySeq;
  const active = lastActivity > lastContact;
  if (active) lastContact = lastActivity;
  try {
    await ask("api/session", undefined, active ? { "X-Billing-Active": "1" } : {});
    if (seq === visibilitySeq && !recheckNeeded) {
      document.body.hidden = document.hidden;
    }
  } catch {
    if (session) lockPage();
  } finally {
    checking = false;
    if (recheckNeeded && session && !document.hidden) {
      recheckNeeded = false;
      checkSession();
    }
  }
}

async function launch() {
  const ticket = location.hash.slice(1);
  history.replaceState(null, "", location.pathname);
  if (!/^[A-Za-z0-9_-]{43}$/.test(ticket)) return lockPage();
  try {
    const response = await fetch("api/launch", {
      method: "POST", headers: { Authorization: `Bearer ${ticket}` }, redirect: "error",
    });
    if (!response.ok) return lockPage();
    session = (await response.json()).token;
  } catch {
    return lockPage();
  }
  $("lock").addEventListener("click", lockPage);
  addEventListener("pagehide", lockPage);
  for (const name of ["keydown", "pointerdown", "scroll"]) {
    addEventListener(name, () => {
      if (!session) return;
      if (Date.now() - lastActivity >= IDLE_MS) return lockPage();
      lastActivity = Date.now();
    });
  }
  document.addEventListener("visibilitychange", () => {
    if (!session) return;
    visibilitySeq += 1;
    document.body.hidden = true;
    checkSession();
  });
  setInterval(checkSession, 10_000);
  whileBusy("Loading your claims…", loadOwn);
}

launch();
