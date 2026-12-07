const fs = require("node:fs");
const path = require("node:path");
const { createWorker } = require("./paddle_bridge.cjs");
const {
  extractDriver, supportChecks, formChecks, formValueIsUsable, confident,
  linesFromTsv, formFields, formValidators, secondEngineSupport, secondEngineFormCandidates,
  primaryFormText, supportEvidence,
} = require("./extract_fields.cjs");

async function readSingleLine(worker, image, characters = "", mode = "7", requireConfidence = true) {
  await worker.setParameters({ tessedit_pageseg_mode: mode, tessedit_char_whitelist: characters });
  try {
    const { data } = await worker.recognize(image, {}, { text: false, tsv: true });
    const [line, ...extra] = linesFromTsv(data.tsv);
    return line && !extra.length && (!requireConfidence || confident(line.words)) ? line.text : null;
  } finally {
    await worker.setParameters({ tessedit_pageseg_mode: "3", tessedit_char_whitelist: "" });
  }
}

async function readFormBoxes(worker, directory, tsv, recovered, windows, supportTsv) {
  if (!fs.existsSync(directory)) return;
  const evidence = supportEvidence(supportTsv, recovered);
  const normalized = (value) => value?.toLowerCase().replace(/\s+/g, " ");
  for (const [index, field] of formFields.entries()) {
    const primary = primaryFormText(index, tsv);
    const primaryValue = primary && formValidators[field](primary);
    const existing = recovered["form:" + field] || primaryValue;
    const expected = field === "Date of birth" ? evidence.aadhaarDob
      : field === "Name" && normalized(evidence.aadhaarName) === normalized(evidence.licenceName)
        ? evidence.aadhaarName : null;
    const existingUsable = formValueIsUsable(field, tsv, recovered);
    if (existingUsable && (!expected || normalized(existing) === normalized(expected))) continue;
    const image = path.join(directory, `field-${index}.png`);
    if (!fs.existsSync(image)) continue;
    const characters = ["Phone number", "Aadhaar number"].includes(field) ? "0123456789" : "";
    const cropped = await readSingleLine(worker, image, characters);
    let value = cropped && formValidators[field](cropped);
    const candidates = secondEngineFormCandidates(windows, index);
    const alternate = path.join(directory, `alt-${index}.png`);
    if ((!value || (expected && normalized(value) !== normalized(expected))) && fs.existsSync(alternate)) {
      const enhanced = await readSingleLine(worker, alternate, characters);
      const enhancedValue = enhanced && formValidators[field](enhanced);
      if (enhancedValue && (!value || normalized(enhancedValue) === normalized(expected))) {
        value = enhancedValue;
      }
    }
    if (!value && candidates.length && new Set(candidates).size === 1) {
      const [candidate] = candidates;
      const raw = await readSingleLine(worker, image, characters, "7", false);
      if (candidate === primaryValue ||
          (raw && candidate === formValidators[field](raw)) ||
          (candidates.length >= 2 && field !== "Licence number")) value = candidate;
    }
    if (!value && field === "Licence number") {
      const lettersImage = path.join(directory, "licence-prefix.png");
      const digitsImage = path.join(directory, "licence-digits.png");
      if (fs.existsSync(lettersImage) && fs.existsSync(digitsImage)) {
        let letters = await readSingleLine(worker, lettersImage, "ABCDEFGHIJKLMNOPQRSTUVWXYZ");
        if (!/^[A-Z]{2}$/.test(letters || "")) {
          const primary = await readSingleLine(worker, image, "", "7", false);
          const first = primary?.match(/^([A-Z]{2})[\dOIL]/)?.[1] ||
            primaryFormText(index, tsv)?.match(/^([A-Z]{2})[\dOIL]/)?.[1];
          const secondary = (windows["field-7"] || []).join(" ").match(/^([A-Z]{2})[\dOIL]/)?.[1] ||
            (windows.form || []).find((line, i, list) => i > 0 && /driving licen[cs]e number/i.test(list[i - 1]))
              ?.match(/^([A-Z]{2})[\dOIL]/)?.[1];
          if (first && first === secondary) letters = first;
        }
        let digits = await readSingleLine(worker, digitsImage, "0123456789", "8");
        const regionImage = path.join(directory, "licence-region.png");
        const serialImage = path.join(directory, "licence-serial.png");
        if (!digits && fs.existsSync(regionImage) && fs.existsSync(serialImage)) {
          const region = await readSingleLine(worker, regionImage, "0123456789", "8");
          const serial = await readSingleLine(worker, serialImage, "0123456789", "8");
          if (/^\d{2}$/.test(region) && /^\d{11}$/.test(serial)) digits = region + serial;
        }
        if (letters && digits) value = formValidators[field](letters + digits);
        if (!value && letters && candidates.length && new Set(candidates).size === 1) {
          const raw = await readSingleLine(worker, digitsImage, "0123456789", "7", false);
          const combined = raw && formValidators[field](letters + raw);
          if (combined && candidates[0] === combined) value = combined;
        }
        const windowsDigits = (windows["licence-digits"] || []).join("").replace(/\s/g, "");
        if (!value && letters && (windowsDigits || recovered.licenceNumberForRetry)) {
          const raw = await readSingleLine(worker, digitsImage, "0123456789", "7", false);
          const combined = raw && formValidators[field](letters + raw);
          if (combined && (combined === recovered.licenceNumberForRetry ||
              (/^\d{13}$/.test(windowsDigits) && combined === formValidators[field](letters + windowsDigits)))) {
            value = combined;
          }
        }
      }
    }
    if (value && (!existingUsable || normalized(value) === normalized(expected))) {
      recovered["form:" + field] = value;
    }
  }
}

async function rereadFields(worker, image, tsv, checks, recovered) {
  const page = tsv.split("\n").find((line) => line.startsWith("1\t"))?.split("\t");
  if (!page) return;
  const pageWidth = Number(page[8]);
  const pageHeight = Number(page[9]);
  for (const { key, candidate, validate, characters } of checks) {
    if (!candidate || !candidate.words.length || (validate(candidate.text) && confident(candidate.words))) continue;
    const { words } = candidate;
    const left = Math.max(0, Math.min(...words.map((word) => word.left)) - 12);
    const top = Math.max(0, Math.min(...words.map((word) => word.top)) - 10);
    const right = Math.min(pageWidth, Math.max(...words.map((word) => word.left + word.width)) + 12);
    const bottom = Math.min(pageHeight, Math.max(...words.map((word) => word.top + word.height)) + 10);
    if (!(right > left && bottom > top)) continue;
    await worker.setParameters({ tessedit_pageseg_mode: "7", tessedit_char_whitelist: characters });
    try {
      const rectangle = { left, top, width: right - left, height: bottom - top };
      const { data } = await worker.recognize(image, { rectangle }, { text: false, tsv: true });
      const [line, ...extra] = linesFromTsv(data.tsv);
      if (line && !extra.length && confident(line.words)) {
        const value = validate(line.text);
        if (value) recovered[key] = value;
      }
    } finally {
      await worker.setParameters({ tessedit_pageseg_mode: "3", tessedit_char_whitelist: "" });
    }
  }
}

function saveCsv(file, headers, rows) {
  const cell = (value) => {
    const text = String(value ?? "");
    const safe = /^[\s]*[=+@-]/.test(text) ? "'" + text : text;
    return '"' + safe.replaceAll('"', '""') + '"';
  };
  const csv = [headers, ...rows.map((row) => headers.map((key) => row[key]))]
    .map((row) => row.map(cell).join(",")).join("\r\n");
  fs.writeFileSync(file, "\uFEFF" + csv + "\r\n");
}

async function verifySeparateCards(worker, directory, driver) {
  const formMarkers = [/driver training|assessment registration form/i, /training cent(?:re|er) location/i,
    /trainee full name/i, /assessment date/i, /trainee signature/i];
  for (const [page, label] of [["aadhaar-page", "Aadhaar"], ["licence-page", "driving licence"]]) {
    const image = path.join(directory, page + ".png");
    if (!fs.existsSync(image)) continue;
    const { data } = await worker.recognize(image);
    const text = data.text || "";
    const looksLikeForm = formMarkers.filter((marker) => marker.test(text)).length >= 2;
    const swapped = page === "aadhaar-page"
      ? /driving licen[cs]e|class of vehicle/i.test(text) && !/aadhaar/i.test(text)
      : /aadhaar/i.test(text) && !/driving licen[cs]e|class of vehicle|\bdl\s*(?:no|number)/i.test(text);
    if (looksLikeForm || swapped) {
      throw new Error(`PDF_LAYOUT: Driver ${driver}: expected ${label} after the form pages. Use one driver per PDF and check the page order.`);
    }
  }
}

function mergeFormPages(first, second) {
  const lines = second.trim().split(/\r?\n/).filter((line) => /^\d+\t/.test(line));
  const otherPage = lines.map((line) => line.replace(/^(\d+\t)\d+\t/, (_, level) => level + "2\t"));
  return first.trimEnd() + "\n" + otherPage.join("\n");
}

async function main() {
  const [modelDirectory, imageRoot, outputDirectory, today, secondEngineFile] = process.argv.slice(2);
  if (!modelDirectory || !imageRoot || !outputDirectory || !/^\d{4}-\d{2}-\d{2}$/.test(today || "")) {
    throw new Error("Usage: node validate_batch.cjs <models> <images> <output> <YYYY-MM-DD> [windows-ocr.json]");
  }
  const drivers = fs.readdirSync(imageRoot)
    .map((name) => /^driver-(\d+)$/.exec(name)?.[1])
    .filter(Boolean).map(Number).sort((a, b) => a - b);
  if (!drivers.length) throw new Error("No driver image directories found.");
  const rows = [];
  const flags = [];
  const secondary = secondEngineFile ? JSON.parse(fs.readFileSync(secondEngineFile, "utf8")) : {};
  const worker = await createWorker("eng", 1, {
    langPath: path.resolve(modelDirectory), cacheMethod: "none",
  });
  try {
    for (const driver of drivers) {
      const recognition = [];
      const recovered = {};
      const windows = secondary[`driver-${driver}`] || {};
      const driverDirectory = path.join(imageRoot, `driver-${driver}`);
      await verifySeparateCards(worker, driverDirectory, driver);
      const multiForm = fs.existsSync(path.join(driverDirectory, "form-2.png"));
      for (const page of multiForm ? ["form", "form-2", "supporting-documents"] : ["form", "supporting-documents"]) {
        const image = path.join(driverDirectory, page + ".png");
        const { data } = await worker.recognize(image, {}, { text: false, tsv: true });
        recognition.push(data.tsv);
        const checks = page.startsWith("form") ? formChecks(data.tsv) : supportChecks(data.tsv);
        await rereadFields(worker, image, data.tsv, checks, recovered);
      }
      const formTsv = multiForm ? mergeFormPages(recognition[0], recognition[1]) : recognition[0];
      const supportingTsv = recognition.at(-1);
      Object.assign(recovered, { ...secondEngineSupport(windows, supportingTsv), ...recovered });
      if (!multiForm) {
        await readFormBoxes(worker, path.join(driverDirectory, "form-fields"), formTsv, recovered, windows, supportingTsv);
      }
      const result = extractDriver(driver, formTsv, supportingTsv, today, recovered);
      for (const field of ["Date of birth", "Assessment date", "Licence expiry date"]) {
        if (result.row[field]) result.row[field] = result.row[field].split("-").reverse().join("-");
      }
      rows.push(result.row);
      for (const { field, reason } of result.issues) {
        flags.push({ Driver: driver, Field: field, Reason: reason });
      }
      if (process.env.PADDLE_REVIEW_PROGRESS) {
        fs.writeFileSync(process.env.PADDLE_REVIEW_PROGRESS, String(rows.length));
      }
      worker.clearCache();
    }
  } finally {
    await worker.terminate();
  }
  fs.mkdirSync(outputDirectory, { recursive: true });
  saveCsv(path.join(outputDirectory, "driver_validation.csv"), Object.keys(rows[0]), rows);
  saveCsv(path.join(outputDirectory, "flagged_fields.csv"), ["Driver", "Field", "Reason"], flags);
  console.log(`Processed ${rows.length} drivers and recorded ${flags.length} flags.`);
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});

