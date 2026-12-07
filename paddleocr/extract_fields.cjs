// Field extraction and cross-checks for the two-page driver packet.
const MIN_WORD_CONFIDENCE = 60;
const FIELD_LABELS = [
  ["Location", /training cent(?:re|er) location/i],
  ["Name", /trainee full name/i],
  ["Aadhaar number", /aadhaar number/i],
  ["Date of birth", /date of birth/i],
  ["Gender", /gender/i],
  ["Phone number", /phone number/i],
  ["Assessment date", /assessment date/i],
  ["Licence number", /driving licen[cs]e number/i],
  ["Licence type", /licen[cs]e type/i],
  ["Licence expiry date", /licen[cs]e expiry date/i],
];

function linesFromTsv(tsv) {
  const lines = new Map();
  for (const row of tsv.trim().split(/\r?\n/).slice(1)) {
    const parts = row.split("\t");
    const word = parts[11]?.trim();
    if (parts[0] !== "5" || !word) continue;
    const key = parts.slice(1, 5).join(":");
    const line = lines.get(key) || { text: "", words: [], page: parts[1] };
    const start = line.text.length + (line.text ? 1 : 0);
    line.text = [line.text, word].filter(Boolean).join(" ");
    const [left, top, width, height] = parts.slice(6, 10).map(Number);
    line.words.push({ start, end: line.text.length, confidence: Number(parts[10]), left, top, width, height });
    lines.set(key, line);
  }
  return Array.from(lines.values());
}

function dateValue(text) {
  const cleaned = text.trim().replace(/[–—]/g, "-").replace(/\s*([-/.])\s*/g, "$1");
  const dayFirst = cleaned.match(/^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$/);
  const yearFirst = cleaned.match(/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/);
  const monthName = cleaned.match(/^(\d{1,2})[ -]+([a-z]{3,9})[ -]+(\d{4})$/i);
  const monthFirst = cleaned.match(/^([a-z]{3,9})[ -]+(\d{1,2}),?[ -]+(\d{4})$/i);
  const months = ["January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December"];
  let day, month, year;
  if (dayFirst) [, day, month, year] = dayFirst;
  else if (yearFirst) [, year, month, day] = yearFirst;
  else if (monthName || monthFirst) {
    let name;
    if (monthName) [, day, name, year] = monthName;
    else [, name, day, year] = monthFirst;
    const token = name.toLowerCase();
    month = months.findIndex((item) => [item.toLowerCase(), item.slice(0, 3).toLowerCase()].includes(token)) + 1;
  } else return null;
  const utc = new Date(Date.UTC(+year, +month - 1, +day));
  if (utc.getUTCDate() !== +day || utc.getUTCMonth() + 1 !== +month ||
      utc.getUTCFullYear() !== +year) return null;
  return utc.toISOString().slice(0, 10);
}

const nameValue = (value) => /^[\p{L} .'’\-]{3,}$/u.test(value) ? value : null;
const digits = (value) => value.replace(/\s/g, "");
const aadhaarValue = (value) => /^\d{12}$/.test(digits(value)) ? digits(value) : null;
const licenceValue = (value) => {
  const clean = value.replace(/[ -]/g, "").toUpperCase();
  return /^[A-Z]{2}\d{13}$/.test(clean) ? clean : null;
};
const VALIDATORS = {
  Location: nameValue,
  Name: nameValue,
  "Aadhaar number": aadhaarValue,
  "Date of birth": dateValue,
  Gender: (value) => ["Male", "Female", "Other"].find((item) => item.toLowerCase() === value.toLowerCase()),
  "Phone number": (value) => /^[6-9]\d{9}$/.test(digits(value)) ? digits(value) : null,
  "Assessment date": dateValue,
  "Licence number": licenceValue,
  "Licence type": (value) => /^(LMV|HMV|HGMV|HPMV|MGV|MPV|MCWG|MCWOG|MC50CC|TRANS|TRAILER)$/i.test(value) ? value.toUpperCase() : null,
  "Licence expiry date": dateValue,
};

function matchingWords(line, match) {
  const start = match.index + match[0].lastIndexOf(match[1]);
  const end = start + match[1].length;
  return line.words.filter((word) => word.end > start && word.start < end);
}

function supportingCandidate(lines, label, pattern) {
  const index = lines.findIndex(({ text }) => label.test(text));
  if (index < 0) return null;
  for (const line of lines.slice(index, index + 3)) {
    const match = line.text.match(pattern);
    if (match) return { text: match[1], words: matchingWords(line, match) };
  }
  return null;
}

function confident(words) {
  return words.length > 0 && words.every(({ confidence }) => confidence >= MIN_WORD_CONFIDENCE);
}

function splitDocuments(support) {
  const aadhaarStart = support.findIndex(({ text }) => /aadhaar.*specimen/i.test(text));
  const licenceStart = support.findIndex(({ text }) => /driving licen[cs]e.*specimen/i.test(text));
  return {
    aadhaar: aadhaarStart >= 0 && licenceStart > aadhaarStart
      ? support.slice(aadhaarStart + 1, licenceStart) : [],
    licence: licenceStart >= 0 ? support.slice(licenceStart + 1) : [],
  };
}

const DOB_LABEL = /\b(?:[dp]ob|date of birth)\b/i;
const DATE_PATTERN = /\b(\d{4}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*\d{1,2}|\d{1,2}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*\d{4}|\d{1,2} +[a-z]{3,9} +\d{4})\b/i;
const SUPPORT_NAME_PATTERN = /(?:^|[|_])\s*([\p{L}][\p{L} .'’\-]+\s+[\p{L} .'’\-]+)\s*$/u;

function supportChecks(supportTsv) {
  const { aadhaar, licence } = splitDocuments(linesFromTsv(supportTsv));
  return selectSupportChecks(aadhaar, licence);
}

function selectSupportChecks(aadhaar, licence) {
  return [
    { key: "aadhaarName", candidate: supportingCandidate(aadhaar, /\bname\b/i, SUPPORT_NAME_PATTERN), validate: nameValue, characters: "" },
    { key: "licenceName", candidate: supportingCandidate(licence, /\bname\b/i, SUPPORT_NAME_PATTERN), validate: nameValue, characters: "" },
    { key: "aadhaarDob", candidate: supportingCandidate(aadhaar, DOB_LABEL, DATE_PATTERN), validate: dateValue, characters: "0123456789/-." },
  ];
}

function secondEngineSupport(pages, primaryTsv) {
  const textLines = (pages["supporting-documents"] || []).map((text) => ({ text, words: [] }));
  const { aadhaar, licence } = splitDocuments(textLines);
  const values = {};
  for (const { key, candidate, validate } of selectSupportChecks(aadhaar, licence)) {
    const value = candidate && validate(candidate.text);
    if (value) values[key] = value;
  }
  const numberLabel = /\bdl\s*(?:no|number)\b/i;
  const numberPattern = /\b([A-Z]{2}\d{2}[ -]?\d{11})\b/i;
  const windowsNumber = supportingCandidate(licence, numberLabel, numberPattern);
  const primaryCards = splitDocuments(linesFromTsv(primaryTsv));
  const primary = supportingCandidate(primaryCards.licence, numberLabel, numberPattern);
  const primaryNumber = primary && confident(primary.words) && licenceValue(primary.text);
  values.licenceNumberForRetry = primaryNumber || (windowsNumber && licenceValue(windowsNumber.text));
  return values;
}

function secondEngineFormCandidates(pages, index) {
  const [field, label] = FIELD_LABELS[index];
  const validate = VALIDATORS[field];
  const formLine = formCandidate((pages.form || []).map((text) => ({ text })), label);
  const values = [formLine?.text, (pages[`field-${index}`] || []).join(" "), (pages[`alt-${index}`] || []).join(" ")];
  if (field === "Licence number") {
    const piece = (key) => (pages["licence-" + key] || []).join("").replace(/\s/g, "");
    values.push(piece("prefix") + piece("digits"), piece("prefix") + piece("region") + piece("serial"));
  }
  return values.map((value) => value && validate(value)).filter(Boolean);
}

function formCandidate(lines, label) {
  const index = lines.findIndex(({ text }) => label.test(text));
  if (index < 0) return null;
  const next = lines[index + 1];
  if (!next || next.page !== lines[index].page || FIELD_LABELS.some(([, other]) => other.test(next.text))) return null;
  return next;
}

function formChecks(formTsv) {
  const form = linesFromTsv(formTsv);
  return FIELD_LABELS.filter(([field]) => [
    "Name", "Aadhaar number", "Date of birth", "Licence number",
    "Assessment date", "Licence expiry date",
  ].includes(field)).map(([field, label]) => ({
    key: "form:" + field,
    candidate: formCandidate(form, label),
    validate: VALIDATORS[field],
    characters: field === "Aadhaar number" ? "0123456789" : "",
  }));
}

function formValueIsUsable(key, formTsv, recovered) {
  if (recovered["form:" + key]) return true;
  const label = FIELD_LABELS.find(([field]) => field === key)[1];
  const candidate = formCandidate(linesFromTsv(formTsv), label);
  return candidate && confident(candidate.words) && VALIDATORS[key](candidate.text);
}

function primaryFormText(index, formTsv) {
  return formCandidate(linesFromTsv(formTsv), FIELD_LABELS[index][1])?.text;
}

function supportEvidence(supportTsv, recovered) {
  return Object.fromEntries(supportChecks(supportTsv).map(({ key, candidate, validate }) => [
    key, candidate && confident(candidate.words) && validate(candidate.text) || recovered[key] || null,
  ]));
}

function summarizeIssues(issues) {
  const fields = new Set(issues.map(({ field }) => field));
  const formReadIssue = ({ reason }) => /^(Missing or invalid form value|Low OCR confidence on form)$/.test(reason);
  const unreadable = new Set(issues.filter(formReadIssue).map(({ field }) => field));
  if (unreadable.size > 3) {
    const other = issues.filter((issue) => !formReadIssue(issue));
    const details = other.length ? summarizeIssues(other).replace(/\.$/, "") + " · " : "";
    return details + "Several details on the form were unclear.";
  }
  if (fields.size > 1 && issues.every(formReadIssue)) {
    return [...fields].join(", ") + " could not be read reliably.";
  }
  if (fields.size > 1) {
    const ordered = [...issues].sort((a, b) => {
      const priority = ({ field, reason }) => /expired|future/.test(reason) ? 0 : field === "Name" && / differ$/.test(reason) ? 1 : 2;
      return priority(a) - priority(b);
    });
    const messages = [...new Set(ordered.map((issue) => / differ$/.test(issue.reason)
      ? issue.field + " mismatch"
      : formReadIssue(issue) ? issue.field + " could not be read reliably" : issue.field + " — " + issue.reason))];
    return messages.slice(0, 2).join(" · ") + (messages.length > 2 ? " · See Flagged fields for more." : "");
  }
  if (!issues.length) return "";
  const [{ field, reason }] = issues;
  if (issues.every((issue) => / differ$/.test(issue.reason))) return field + " mismatch";
  if (issues.length > 1) return field + " needs review. See Flagged fields.";
  return field + " — " + reason;
}

function extractDriver(driver, formTsv, supportTsv, today, recovered = {}) {
  const form = linesFromTsv(formTsv);
  const issues = [];
  const row = { "Sr No": driver };
  for (const [field, label] of FIELD_LABELS) {
    if (recovered["form:" + field]) {
      row[field] = recovered["form:" + field];
      continue;
    }
    const next = formCandidate(form, label);
    const value = next && VALIDATORS[field](next.text);
    if (!value || !confident(next.words)) {
      row[field] = null;
      issues.push({ field, reason: !value ? "Missing or invalid form value" : "Low OCR confidence on form" });
      continue;
    }
    row[field] = value;
  }

  const evidence = supportEvidence(supportTsv, recovered);
  const compare = (field, evidence, document) => {
    if (!evidence) issues.push({ field, reason: `Unreadable or missing on ${document}` });
    else if (row[field] && row[field].toLowerCase().replace(/\s+/g, " ") !== evidence.toLowerCase().replace(/\s+/g, " ")) {
      issues.push({ field, reason: `Form and ${document} differ` });
    }
  };
  compare("Name", evidence.aadhaarName, "Aadhaar");
  compare("Name", evidence.licenceName, "driving licence");
  compare("Date of birth", evidence.aadhaarDob, "Aadhaar");
  const nameIssues = issues.filter(({ field }) => field === "Name");
  if (nameIssues.length && !nameIssues.some(({ reason }) => / differ$/.test(reason))) row.Name = null;
  if (issues.some(({ field }) => field === "Date of birth")) row["Date of birth"] = null;
  if (row["Aadhaar number"]) row["Aadhaar number"] = "XXXX XXXX " + row["Aadhaar number"].slice(-4);

  let failed = false;
  const assessment = row["Assessment date"];
  const expiry = row["Licence expiry date"];
  if (assessment && assessment > today) {
    issues.push({ field: "Assessment date", reason: "Assessment date is in the future" });
    failed = true;
    row["Assessment date"] = null;
  }
  if (expiry && (expiry < today || (assessment && expiry <= assessment))) {
    issues.push({ field: "Licence expiry date", reason: "Licence is expired or expires by the assessment date" });
    failed = true;
  } else if (expiry && (Date.parse(expiry) - Date.parse(today)) / 86400000 <= 90) {
    issues.push({ field: "Licence expiry date", reason: "Licence expires within 90 days" });
  }
  row["Check status"] = failed ? "Failed" : issues.length ? "Needs review" : "Verified";
  row.Reason = summarizeIssues(issues);
  return { row, issues };
}

module.exports = { extractDriver, summarizeIssues, supportChecks, formChecks, formValueIsUsable, confident, linesFromTsv,
  secondEngineSupport, secondEngineFormCandidates, primaryFormText, supportEvidence,
  formFields: FIELD_LABELS.map(([field]) => field), formValidators: VALIDATORS };
