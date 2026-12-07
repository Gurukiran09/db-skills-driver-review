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
}

batchForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!form.elements.reviewDate.reportValidity()) return;
  const workbookName = selectedWorkbook();
  if (!workbookName) return;
  const batchMessage = document.querySelector("#batch-message");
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
  batchMessage.hidden = false;
  batchMessage.className = "";
  batchMessage.textContent = pdf ? "Reviewing the PDF." : "Reviewing the batch. Keep this page open while the scans are processed.";
  const controls = document.querySelectorAll("form input, form button");
  for (const control of controls) control.disabled = true;
  try {
    const response = await fetch(pdf ? "/api/pdf" : "/api/batch", {
      method: "POST",
      headers: { "Content-Type": pdf ? "application/pdf" : "application/zip", "X-Driver-Review": "1", "X-Review-Date": reviewDate, "X-Workbook-Name": workbookName },
      body: archive,
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Batch review could not be completed.");
    showSavedCount(data);
    batchMessage.textContent = "Saved to " + data.registerName + ". Select Download selected workbook to get Excel.";
  } catch (error) {
    batchMessage.className = "error";
    batchMessage.textContent = error.message;
  } finally {
    for (const control of controls) control.disabled = false;
  }
});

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
