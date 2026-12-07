// Extract user-confirmed labels from a single form, without the driver schema.
const fs = require("node:fs");
const path = require("node:path");
const { createHmac } = require("node:crypto");
const { createWorker } = require("./paddle_bridge.cjs");
const { linesFromTsv, confident } = require("./extract_fields.cjs");

const cleanLabel = (text) => text.trim().replace(/^\d{1,3}[.)]\s*/, "").trim();
const key = (text) => cleanLabel(text).toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
const labelPattern = /^([\p{L}][\p{L}\p{N} &/().#'-]{1,78})\s*[:：]\s*(.*)$/u;

function identify(lines) {
  const suggestions = new Map();
  for (const { text } of lines) {
    const cleaned = cleanLabel(text);
    const pair = cleaned.match(labelPattern);
    const standalone = /^\d{1,3}[.)]\s/.test(text) && /^[\p{L}][\p{L}\p{N} &/().#'-]{1,78}$/u.test(cleaned);
    if (pair || standalone) {
      const label = (pair ? pair[1] : cleaned).trim();
      suggestions.set(key(label), label);
    }
  }
  return [...suggestions.values()].slice(0, 100);
}

function inlineValue(line, text) {
  const start = line.text.lastIndexOf(text);
  const words = line.words.filter((word) => word.end > start && word.start < start + text.length);
  return start >= 0 && confident(words) ? text : null;
}

function fallbackReference(header, lines) {
  const label = header.split(" (", 1)[0].trim().toLowerCase().replace("license", "licence");
  const aadhaar = /^aadhaa?r\s*(?:number|no\.?|id)?$/i.test(label);
  const licence = /^(?:(?:driving )?licence (?:number|no\.?)|dl (?:number|no\.?))$/.test(label);
  let values = [];
  if (aadhaar) {
    values = lines.map((line) => line.replace(/^\s*(?:aadhaa?r(?:\s*(?:number|no\.?))?\s*:\s*)?/i, "").trim())
      .filter((line) => /^\d{4}\s*\d{4}\s*\d{4}$/.test(line)).map((line) => line.replace(/\s/g, ""));
  } else if (licence) {
    values = lines.flatMap((line, index) => {
      const anchor = /^\s*(?:DL\s*(?:No\.?|Number)|Driving Licen[cs]e Number)\s*:?\s*(.*)$/i.exec(line);
      if (!anchor) return [];
      const value = (anchor[1] || lines[index + 1] || "").replace(/[\s-]/g, "").toUpperCase();
      return /^[A-Z]{2}\d{13}$/.test(value) ? [value] : [];
    });
  }
  const unique = [...new Set(values)];
  if (unique.length !== 1) return null;
  if (!aadhaar) return { value: unique[0] };
  const fingerprint = createHmac("sha256", process.env.DRIVER_REFERENCE_KEY || "").update(unique[0]).digest("hex");
  return { value: "XXXX XXXX " + unique[0].slice(-4), fingerprint };
}

function readFields(pages, headers, reference) {
  const known = new Set(headers.map(key));
  return headers.map((header) => {
    const aadhaar = /^aadhaa?r\s*(?:number|no\.?|id)?$/i.test(header.trim());
    const labels = new Set([key(header)]);
    if (reference) {
      const label = header.split(" (", 1)[0].trim().toLowerCase().replace("license", "licence");
      const aliases = /^(?:trainee |driver )?(?:full )?name$/.test(label) ? ["Name", "Full Name"]
        : /^(date of birth|dob)$/.test(label) ? ["DOB", "Date of Birth"]
        : /^(gender|sex)$/.test(label) ? ["Gender", "Sex"]
        : /^(?:(?:driving )?licence (?:number|no\.?)|dl (?:number|no\.?))$/.test(label)
          ? ["DL No.", "DL Number", "Driving Licence Number", "Licence Number"] : [];
      for (const alias of aliases) labels.add(key(alias));
    }
    const values = new Set();
    for (const lines of pages) {
      for (const [index, line] of lines.entries()) {
        const cleaned = cleanLabel(line.text).replace(/^[|_\s]+/, "");
        if (reference && aadhaar && /^\d{4}\s*\d{4}\s*\d{4}$/.test(cleaned) &&
            inlineValue(line, cleaned)) values.add(cleaned);
        const pair = cleaned.match(labelPattern);
        if (!labels.has(key(pair ? pair[1] : cleaned))) continue;
        if (pair?.[2]) {
          const value = inlineValue(line, pair[2].trim());
          if (value) values.add(value);
          continue;
        }
        const next = lines[index + 1];
        const candidate = next?.text.replace(/^[|_\s]+/, "").trim();
        if (!candidate || known.has(key(candidate)) || cleanLabel(candidate).match(labelPattern) ||
            !inlineValue(next, candidate)) continue;
        const a = line.words[0], b = next.words[0];
        if (a && b && b.top > a.top && b.top - a.top <= Math.max(a.height, b.height) * 3 &&
            Math.abs(a.left - b.left) <= Math.max(35, a.height)) {
          values.add(candidate);
        }
      }
    }
    if (values.size !== 1) return { value: "", reason: values.size > 1 ? "More than one value was found." : "The value could not be read reliably." };
    let [value] = values;
    if (aadhaar) {
      const digits = value.replace(/\D/g, "");
      if (digits.length !== 12) return { value: "", reason: "The Aadhaar number could not be read reliably." };
      const fingerprint = createHmac("sha256", process.env.DRIVER_REFERENCE_KEY || "").update(digits).digest("hex");
      return { value: "XXXX XXXX " + digits.slice(-4), fingerprint };
    }
    return { value };
  });
}

async function main() {
  const [model, images, fieldsPath, destination, mode, secondary] = process.argv.slice(2);
  const headers = JSON.parse(fs.readFileSync(fieldsPath, "utf8"));
  const worker = await createWorker("eng", 1, { langPath: path.resolve(model), cacheMethod: "none" });
  const pages = [];
  try {
    for (const name of fs.readdirSync(images).sort()) {
      const result = await worker.recognize(path.join(images, name), {}, { text: false, tsv: true });
      pages.push(linesFromTsv(result.data.tsv));
    }
  } finally {
    await worker.terminate();
  }
  const fields = headers.length ? readFields(pages, headers, mode === "reference") : [];
  if (mode === "reference" && secondary) {
    const records = JSON.parse(fs.readFileSync(secondary, "utf8"));
    const lines = Object.values(records).flatMap((page) => page["supporting-documents"] || []);
    for (const [index, header] of headers.entries()) {
      if (!fields[index].value && fields[index].reason === "The value could not be read reliably.") {
        fields[index] = fallbackReference(header, lines) || fields[index];
      }
    }
  }
  fs.writeFileSync(destination, JSON.stringify({
    suggestions: identify(pages.flat()),
    fields,
  }));
}

main().catch(() => { console.error("The custom form reader could not finish."); process.exitCode = 1; });

