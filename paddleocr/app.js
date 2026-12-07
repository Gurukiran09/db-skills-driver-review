const form = document.querySelector("#review-form");
const message = document.querySelector("#message");
const processButton = document.querySelector("#process");
const batchForm = document.querySelector("#batch-form");
const registerMessage = document.querySelector("#register-message");
const registerSelect = document.querySelector("#register-select");
const registerName = document.querySelector("#register-name");

function showRegisterMessage(text) {
  registerMessage.hidden = false;
  registerMessage.textContent = text;
}

function selectedWorkbook() {
  const name = registerSelect.value || registerName.value.trim();
  if (!/^[A-Za-z0-9][A-Za-z0-9 _-]{0,49}$/.test(name)) {
    showRegisterMessage("Enter a workbook name using letters, numbers, spaces, hyphens, or underscores.");
    registerName.focus();
    return null;
  }
  return name;
}

function addWorkbook(name) {
  if (![...registerSelect.options].some((option) => option.value === name)) {
    registerSelect.add(new Option(name, name), registerSelect.options.length - 1);
  }
}

function showWorkbookSelection() {
  document.querySelector("#new-register").hidden = Boolean(registerSelect.value);
}

registerSelect.addEventListener("change", () => {
  showWorkbookSelection();
  registerMessage.hidden = true;
  if (!registerSelect.value) registerName.focus();
  loadReview(registerSelect.value, true);
});

fetch("/api/registers", { headers: { "X-Driver-Review": "1" } })
  .then((response) => response.ok ? response.json() : { names: [] })
  .then(({ names }) => names.forEach(addWorkbook))
  .catch(() => {});

const now = new Date();
const localDate = new Date(now.getTime() - now.getTimezoneOffset() * 60000);
form.elements.reviewDate.value = localDate.toISOString().slice(0, 10);

for (const input of form.querySelectorAll("input[type=file]")) {
  const preview = input.parentElement.querySelector("img");
  let url = null;
  input.addEventListener("change", () => {
    if (url) URL.revokeObjectURL(url);
    const file = input.files[0];
    url = file ? URL.createObjectURL(file) : null;
    if (url) preview.src = url;
    else preview.removeAttribute("src");
    preview.hidden = !url;
    input.setCustomValidity(file && file.size > 10 * 1024 * 1024 ? "Choose an image under 10 MB." : "");
    message.hidden = true;
  });
}

function encodeImage(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",")[1]);
    reader.onerror = () => reject(new Error("One of the images could not be opened."));
    reader.readAsDataURL(file);
  });
}

function showSavedCount({ registerCount, registerName: name }) {
  addWorkbook(name);
  registerSelect.value = name;
  showWorkbookSelection();
  showRegisterMessage(name + " now contains " + registerCount + (registerCount === 1 ? " record." : " records."));
  loadReview(name, true);
}

const batchMessage = document.querySelector("#batch-message");
const batchJobKey = "driver-review-batch";

function showBatchMessage(text, error = false) {
  batchMessage.hidden = false;
  batchMessage.className = error ? "error" : "";
  batchMessage.textContent = text;
}

function setReviewBusy(busy) {
  for (const control of document.querySelectorAll("form input, form button")) {
    control.disabled = busy;
  }
}

async function trackBatch(jobId) {
  let missing = 0;
  for (;;) {
    let response;
    try {
      response = await fetch("/api/batch-status?job=" + encodeURIComponent(jobId), {
        headers: { "X-Driver-Review": "1" },
        cache: "no-store",
      });
    } catch {
      showBatchMessage("Connection interrupted. Reconnecting to check the batch.");
    }
    if (response?.ok) {
      const job = await response.json();
      missing = 0;
      if (job.state === "saved") return job;
      if (job.state === "error") throw new Error(job.error);
      const count = job.total == null ? "" : " " + job.completed + " of " + job.total;
      if (job.phase === "saving") showBatchMessage("Saving the batch to Excel.");
      else if (job.phase === "ocr") showBatchMessage("Reviewed" + count + " driver packets.");
      else showBatchMessage("Preparing driver packets." + (count ? " Done:" + count + "." : ""));
    } else if (response?.status === 404) {
      if (++missing >= 5) {
        throw new Error("This upload was not accepted or its tracking expired. If an earlier batch is running, wait for it to finish before uploading again.");
      }
    } else if (response) {
      showBatchMessage("Waiting for the server to report batch progress.");
    }
    await new Promise((resolve) => setTimeout(resolve, 2500));
  }
}

async function finishBatch(action) {
  setReviewBusy(true);
  try {
    const data = await action();
    showSavedCount(data);
    showBatchMessage("Saved to " + data.registerName + ". Select Download selected workbook to get Excel.");
  } catch (error) {
    showBatchMessage(error.message, true);
  } finally {
    sessionStorage.removeItem(batchJobKey);
    setReviewBusy(false);
  }
}

batchForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!form.elements.reviewDate.reportValidity()) return;
  const workbookName = selectedWorkbook();
  if (!workbookName) return;
  const archive = batchForm.elements.archive.files[0];
  const pdf = /\.pdf$/i.test(archive.name);
  const reviewDate = form.elements.reviewDate.value;
  if (archive.size > (pdf ? 20 : 200) * 1024 * 1024) {
    batchMessage.hidden = false;
    batchMessage.className = "error";
    batchMessage.textContent = pdf ? "Choose a PDF of up to 20 MB." : "Choose a ZIP of up to 200 MB.";
    return;
  }
  message.hidden = true;
  showBatchMessage(pdf ? "Reviewing the PDF." : "Uploading the ZIP.");
  await finishBatch(async () => {
    const headers = { "Content-Type": pdf ? "application/pdf" : "application/zip", "X-Driver-Review": "1", "X-Review-Date": reviewDate, "X-Workbook-Name": workbookName };
    const jobId = pdf ? null : crypto.randomUUID();
    if (jobId) {
      headers["X-Batch-Id"] = jobId;
      sessionStorage.setItem(batchJobKey, jobId);
    }
    let response;
    try {
      response = await fetch(pdf ? "/api/pdf" : "/api/batch", { method: "POST", headers, body: archive });
    } catch (error) {
      if (jobId) return trackBatch(jobId);
      throw error;
    }
    if (jobId && response.ok) return trackBatch(jobId);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Batch review could not be completed.");
    return data;
  });
});

const linkedBatch = new URLSearchParams(location.hash.slice(1)).get("batch");
if (/^[a-f0-9-]{20,64}$/i.test(linkedBatch || "")) {
  sessionStorage.setItem(batchJobKey, linkedBatch);
  history.replaceState(null, "", location.pathname);
}
const pendingBatch = sessionStorage.getItem(batchJobKey);
if (pendingBatch) {
  showBatchMessage("Checking batch progress.");
  finishBatch(() => trackBatch(pendingBatch));
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const workbookName = selectedWorkbook();
  if (!workbookName) return;
  const fields = ["form", "aadhaar", "licence"];
  const files = fields.map((field) => form.elements[field].files[0]);
  const reviewDate = form.elements.reviewDate.value;
  for (const input of form.querySelectorAll("input,button")) input.disabled = true;
  document.querySelector("#process-batch").disabled = true;
  document.querySelector("#batch-message").hidden = true;
  processButton.textContent = "Reviewing…";
  message.className = "";
  message.hidden = false;
  message.textContent = "Reading and checking the three documents. This can take a moment.";
  try {
    const images = await Promise.all(files.map(encodeImage));
    const payload = Object.fromEntries(fields.map((field, index) => [field, images[index]]));
    const response = await fetch("/api/review", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Driver-Review": "1", "X-Workbook-Name": workbookName },
      body: JSON.stringify({ ...payload, reviewDate }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Review could not be completed.");
    showSavedCount(data);
    message.textContent = "Saved to " + data.registerName + ". Select Download selected workbook to get Excel.";
  } catch (error) {
    message.className = "error";
    message.textContent = error.message;
  } finally {
    for (const input of form.querySelectorAll("input,button")) input.disabled = false;
    document.querySelector("#process-batch").disabled = false;
    processButton.textContent = "Review documents";
  }
});

document.querySelector("#download-register").addEventListener("click", async () => {
  const workbookName = selectedWorkbook();
  if (!workbookName) return;
  try {
    const response = await fetch("/api/register?name=" + encodeURIComponent(workbookName),
      { headers: { "X-Driver-Review": "1" } });
    if (!response.ok) throw new Error((await response.json()).error);
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = response.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/)?.[1] || "driver-register.xlsx";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    showRegisterMessage(error.message);
  }
});

const customForm = document.querySelector("#custom-form");
const customFile = document.querySelector("#custom-file");
const customSupport = document.querySelector("#custom-support");
const customFields = document.querySelector("#custom-fields");
const customName = document.querySelector("#custom-name");
const customChoice = document.querySelector("#custom-book-choice");
const customMessage = document.querySelector("#custom-message");

function setMode(custom) {
  document.querySelector("#driver-workflow").hidden = custom;
  document.querySelector("#custom-workflow").hidden = !custom;
  document.querySelector("#driver-mode").setAttribute("aria-pressed", String(!custom));
  document.querySelector("#custom-mode").setAttribute("aria-pressed", String(custom));
  document.querySelector("#page-title").textContent = custom ? "Review a custom form" : "Driver document review";
}

document.querySelector("#driver-mode").addEventListener("click", () => setMode(false));
document.querySelector("#custom-mode").addEventListener("click", () => setMode(true));

function sayCustom(message) {
  customMessage.textContent = message;
  customMessage.hidden = false;
}

function addCustomBook(name) {
  if (![...customChoice.options].some((option) => option.value === name)) customChoice.add(new Option(name, name));
}

function customWorkbook() {
  return customChoice.value === "__new__" ? customName.value.trim() : customChoice.value;
}

function updateCustomChoice() {
  const create = customChoice.value === "__new__";
  document.querySelector("#custom-name-field").hidden = !create;
  customName.required = create;
}

customFile.addEventListener("change", () => {
  customChoice.value = "";
  customName.value = "";
  updateCustomChoice();
  customMessage.hidden = true;
});

fetch("/api/custom-books", { headers: { "X-Driver-Review": "1" } })
  .then((response) => response.ok ? response.json() : { names: [] })
  .then(({ names }) => names.forEach(addCustomBook)).catch(() => {});

customChoice.addEventListener("change", async () => {
  updateCustomChoice();
  if (customChoice.value === "__new__") {
    customName.value = "";
    customName.focus();
    return;
  }
  const name = customChoice.value;
  if (!name) return;
  try {
    const response = await fetch("/api/custom-columns?name=" + encodeURIComponent(name),
      { headers: { "X-Driver-Review": "1" } });
    if (!response.ok) return;
    const { columns } = await response.json();
    if (customChoice.value === name) {
      customFields.value = columns.join("\n");
      sayCustom("Loaded the columns for " + name + ".");
    }
  } catch {
    sayCustom("The saved columns could not be loaded.");
  }
});

async function reviewCustom(mode) {
  const file = customFile.files[0];
  if (!file) {
    sayCustom("Choose a form image or PDF first.");
    return;
  }
  const pdf = /\.pdf$/i.test(file.name);
  const support = mode === "save" ? customSupport.files[0] : null;
  const supportPdf = support ? /\.pdf$/i.test(support.name) : false;
  if (file.size > (pdf ? 20 : 10) * 1024 * 1024) {
    sayCustom("Choose an image up to 10 MB or a PDF up to 20 MB.");
    return;
  }
  if (support && support.size > (supportPdf ? 20 : 10) * 1024 * 1024) {
    sayCustom("Choose a supporting image up to 10 MB or a supporting PDF up to 20 MB.");
    return;
  }
  const fields = customFields.value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const workbook = customWorkbook();
  if (mode === "save" && !workbook) {
    sayCustom("Choose an existing workbook or enter a name for a new one.");
    return;
  }
  const controls = document.querySelectorAll("#custom-workflow input, #custom-workflow button, #custom-workflow textarea, #custom-workflow select");
  for (const control of controls) control.disabled = true;
  sayCustom("Reading the form.");
  try {
    const response = await fetch("/api/custom", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Driver-Review": "1" },
      body: JSON.stringify({ file: await encodeImage(file), pdf, mode, fields, workbook,
        newWorkbook: mode === "save" && customChoice.value === "__new__",
        support: support ? await encodeImage(support) : null, supportPdf, reviewDate: form.elements.reviewDate.value }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    if (mode === "discover") {
      if (data.suggestions.length) {
        const combined = [...new Set([...fields, ...data.suggestions])];
        customFields.value = combined.join("\n");
        sayCustom("Suggested columns are ready. Check the labels and edit the list before saving.");
      } else sayCustom("No clear field labels were found. Enter the labels from the form, one per line.");
      return;
    }
    addCustomBook(data.workbook);
    customChoice.value = data.workbook;
    updateCustomChoice();
    sayCustom(`Saved to ${data.workbook}. ${data.recordCount} saved records. Select Download workbook to get Excel.`);
  } catch (error) {
    sayCustom(error.message);
  } finally {
    for (const control of controls) control.disabled = false;
  }
}

document.querySelector("#discover-fields").addEventListener("click", () => reviewCustom("discover"));
customForm.addEventListener("submit", (event) => {
  event.preventDefault();
  reviewCustom("save");
});

document.querySelector("#download-custom").addEventListener("click", async () => {
  const name = customChoice.value;
  if (!name || name === "__new__") {
    sayCustom("Choose a saved workbook to download.");
    return;
  }
  try {
    const response = await fetch("/api/custom-book?name=" + encodeURIComponent(name),
      { headers: { "X-Driver-Review": "1" } });
    if (!response.ok) throw new Error((await response.json()).error);
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = response.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/)?.[1] || "custom-form.xlsx";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    sayCustom(error.message);
  }
});

// The register endpoint returns Excel. Render the existing sheets without altering the saved data.
function openWorkbook(buffer) {
  const view = new DataView(buffer);
  const bytes = new Uint8Array(buffer);
  const decode = new TextDecoder();
  let end = view.byteLength - 22;
  const minimum = Math.max(0, end - 65535);
  while (end >= minimum && view.getUint32(end, true) !== 0x06054b50) end--;
  if (end < minimum) throw new Error("The workbook could not be opened.");
  let offset = view.getUint32(end + 16, true);
  const entries = new Map();
  for (let index = 0; index < view.getUint16(end + 10, true); index++) {
    if (view.getUint32(offset, true) !== 0x02014b50) throw new Error("The workbook could not be opened.");
    const nameLength = view.getUint16(offset + 28, true);
    const name = decode.decode(bytes.subarray(offset + 46, offset + 46 + nameLength));
    entries.set(name, {
      method: view.getUint16(offset + 10, true),
      size: view.getUint32(offset + 20, true),
      expandedSize: view.getUint32(offset + 24, true),
      start: view.getUint32(offset + 42, true),
    });
    offset += 46 + nameLength + view.getUint16(offset + 30, true) + view.getUint16(offset + 32, true);
  }
  return async (name) => {
    const entry = entries.get(name);
    if (!entry) return null;
    if (entry.expandedSize > 24 * 1024 * 1024 || view.getUint32(entry.start, true) !== 0x04034b50) {
      throw new Error("The workbook could not be previewed.");
    }
    const start = entry.start + 30 + view.getUint16(entry.start + 26, true) + view.getUint16(entry.start + 28, true);
    const content = bytes.subarray(start, start + entry.size);
    if (entry.method === 0) return decode.decode(content);
    if (entry.method !== 8) throw new Error("The workbook could not be previewed.");
    return new Response(new Blob([content]).stream().pipeThrough(new DecompressionStream("deflate-raw"))).text();
  };
}

function parseWorkbookXml(xml) {
  const document = new DOMParser().parseFromString(xml, "application/xml");
  if (document.querySelector("parsererror")) throw new Error("The workbook could not be previewed.");
  return document;
}

function sheetRows(xml, strings) {
  if (!xml) return [];
  return [...parseWorkbookXml(xml).getElementsByTagName("row")].map((row) => {
    const cells = [];
    for (const cell of row.getElementsByTagName("c")) {
      const letters = cell.getAttribute("r")?.match(/^[A-Z]+/)?.[0] || "A";
      const index = [...letters].reduce((number, letter) => number * 26 + letter.charCodeAt(0) - 64, 0) - 1;
      const raw = cell.getElementsByTagName("v")[0]?.textContent || "";
      const type = cell.getAttribute("t");
      cells[index] = type === "s" ? strings[Number(raw)] || "" : type === "inlineStr"
        ? [...cell.getElementsByTagName("t")].map((part) => part.textContent).join("") : raw;
    }
    return cells;
  });
}

function sheetRecords(rows) {
  const [headers, ...values] = rows;
  return headers ? values.map((row) => Object.fromEntries(
    headers.map((header, index) => [header, row[index] || ""])
  )) : [];
}

const statusStyles = { "Verified": "good", "Needs review": "caution", "Failed": "bad" };
const dateFields = new Set(["Date of birth", "Assessment date", "Licence expiry date"]);
let reviewRequest;

function displayValue(field, value) {
  if (!value) return "—";
  if (/aadhaar/i.test(field)) {
    const digits = value.replace(/\D/g, "");
    return digits.length >= 4 ? "XXXX XXXX " + digits.slice(-4) : "—";
  }
  if (dateFields.has(field) && /^\d+(?:\.\d+)?$/.test(value)) {
    const date = new Date(Date.UTC(1899, 11, 30) + Number(value) * 86400000);
    return Number.isNaN(date.valueOf()) ? "—" : date.toISOString().slice(0, 10).split("-").reverse().join("-");
  }
  return value;
}

function plainReason(reason) {
  return reason.replaceAll("Missing or invalid form value", "The form value was missing, unclear, or in the wrong format")
    .replaceAll("Low OCR confidence on form", "This detail on the form was unclear");
}

function statusBadge(text) {
  const badge = document.createElement("span");
  badge.className = "badge " + (statusStyles[text] || "neutral");
  badge.textContent = text || "—";
  return badge;
}

function inspectRecord(record, flags, focus) {
  const panel = document.querySelector("#record-detail");
  const title = document.querySelector("#detail-title");
  title.textContent = record.Name ? record.Name + " · record " + record["Sr No"] : "Record " + record["Sr No"];
  document.querySelector("#detail-reason").textContent = plainReason(record.Reason || "");
  document.querySelector("#detail-status").replaceChildren(statusBadge(record["Check status"]));
  const values = document.querySelector("#detail-fields");
  values.replaceChildren();
  for (const [field, value] of Object.entries(record)) {
    if (field === "Reason") continue;
    const item = document.createElement("div");
    const label = document.createElement("dt");
    const text = document.createElement("dd");
    label.textContent = field === "Sr No" ? "Sr. no." : field;
    text.textContent = displayValue(field, value);
    item.append(label, text);
    values.append(item);
  }
  const related = flags.filter(({ Driver }) => Driver === record["Sr No"]);
  const list = document.querySelector("#detail-flags");
  list.replaceChildren(...related.map(({ Field, Reason }) => {
    const item = document.createElement("li");
    const label = document.createElement("strong");
    label.textContent = Field;
    item.append(label, document.createTextNode(" — " + plainReason(Reason || "")));
    return item;
  }));
  document.querySelector("#flag-count").textContent = related.length === 1 ? "1 flagged field" : related.length + " flagged fields";
  const flagDetails = document.querySelector("#flag-details");
  flagDetails.hidden = !related.length;
  flagDetails.open = Boolean(related.length);
  panel.hidden = false;
  if (focus) {
    title.focus({ preventScroll: true });
    panel.scrollIntoView({ block: "nearest" });
  }
}

function renderReviews(records, flags, selectNewest) {
  const table = document.querySelector("#records-table");
  const body = document.querySelector("#review-rows");
  const metrics = document.querySelectorAll("#review-summary strong");
  Object.keys(statusStyles).forEach((status, index) => {
    metrics[index].textContent = records.filter((record) => record["Check status"] === status).length;
  });
  document.querySelector("#records-count").textContent = records.length + (records.length === 1 ? " saved record" : " saved records");
  document.querySelector("#review-empty").hidden = Boolean(records.length);
  table.hidden = !records.length;
  body.replaceChildren();
  for (const record of [...records].reverse()) {
    const row = document.createElement("tr");
    const select = (focus = true) => {
      body.querySelector(".is-current")?.classList.remove("is-current");
      body.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
      row.classList.add("is-current");
      button.setAttribute("aria-pressed", "true");
      inspectRecord(record, flags, focus);
    };
    for (const field of ["Sr No", "Name", "Check status", "Reason"]) {
      const cell = document.createElement("td");
      if (field === "Check status") cell.append(statusBadge(record[field]));
      else cell.textContent = field === "Reason" ? plainReason(record[field] || "—") : record[field] || "—";
      row.append(cell);
    }
    const action = document.createElement("td");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "inspect";
    button.textContent = "Inspect";
    button.setAttribute("aria-label", "Inspect record " + record["Sr No"]);
    button.setAttribute("aria-pressed", "false");
    button.setAttribute("aria-controls", "record-detail");
    button.addEventListener("click", () => select());
    action.append(button);
    row.append(action);
    body.append(row);
    if (selectNewest && record === records.at(-1)) select(false);
  }
}

async function loadReview(name, selectNewest = false) {
  reviewRequest?.abort();
  const request = new AbortController();
  reviewRequest = request;
  const empty = document.querySelector("#review-empty");
  document.querySelector("#record-detail").hidden = true;
  document.querySelector("#records-table").hidden = true;
  document.querySelector("#review-workbook-name").textContent = name || "New workbook";
  document.querySelector("#records-count").textContent = name ? "Loading saved reviews…" : "New workbook";
  document.querySelectorAll("#review-summary strong").forEach((metric) => { metric.textContent = "—"; });
  empty.hidden = true;
  try {
    if (!name) {
      empty.textContent = "Saved records will appear after the first upload.";
      renderReviews([], [], false);
      return;
    }
    const response = await fetch("/api/register?name=" + encodeURIComponent(name),
      { headers: { "X-Driver-Review": "1" }, signal: request.signal });
    if (response.status === 404) {
      empty.textContent = "No reviews saved in this workbook yet.";
      renderReviews([], [], false);
      return;
    }
    if (!response.ok) throw new Error("The workbook preview is unavailable.");
    const readXml = openWorkbook(await response.arrayBuffer());
    const [driverXml, flagXml, sharedXml] = await Promise.all(
      ["xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml", "xl/sharedStrings.xml"].map(readXml)
    );
    const strings = sharedXml ? [...parseWorkbookXml(sharedXml).getElementsByTagName("si")]
      .map((item) => item.textContent) : [];
    if (!request.signal.aborted) {
      empty.textContent = "No reviews saved in this workbook yet.";
      renderReviews(sheetRecords(sheetRows(driverXml, strings)), sheetRecords(sheetRows(flagXml, strings)), selectNewest);
    }
  } catch {
    if (request.signal.aborted) return;
    document.querySelector("#records-count").textContent = "Preview unavailable";
    empty.textContent = "Download the selected workbook to view the saved reviews in Excel.";
    empty.hidden = false;
  }
}

loadReview(registerSelect.value, true);
