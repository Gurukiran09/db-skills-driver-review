"""Local browser application for driver document review."""

import argparse
import base64
import binascii
import errno
from importlib.util import find_spec
import csv
from datetime import date, datetime
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
from urllib.parse import parse_qs, urlsplit
import webbrowser
from zipfile import BadZipFile, ZipFile

import openpyxl
import pypdfium2
from openpyxl.styles import Alignment, Font, PatternFill
from PIL import Image, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError

from form_crops import save_crops


ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DRIVER_REVIEW_DATA") or ROOT / "data")
REGISTER = DATA_DIR / "driver-register.xlsx"
MAX_REQUEST = 45 * 1024 * 1024
MAX_IMAGE = 10 * 1024 * 1024
MAX_BATCH = 200 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 24_000_000
REVIEW_LOCK = threading.Lock()
BATCH_JOBS_LOCK = threading.Lock()
BATCH_JOBS = {}
ASSETS = {"/": ("index.html", "text/html"), "/app.css": ("app.css", "text/css"),
          "/app.js": ("app.js", "text/javascript")}
EXCEL_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def load_image(encoded, label):
    if not isinstance(encoded, str) or not encoded:
        raise ValueError(f"Choose an image for {label}.")
    try:
        raw = base64.b64decode(encoded, validate=True)
        return decode_image(raw, label)
    except binascii.Error:
        raise ValueError(f"The {label} image could not be opened.") from None


def decode_image(raw, label):
    if len(raw) > MAX_IMAGE:
        raise ValueError(f"The {label} image exceeds 10 MB.")
    try:
        with Image.open(BytesIO(raw)) as image:
            if image.format not in {"JPEG", "PNG", "WEBP"}:
                raise ValueError(f"Use a JPEG, PNG, or WebP image for {label}.")
            if image.width * image.height > Image.MAX_IMAGE_PIXELS:
                raise ValueError(f"The {label} image has too many pixels. Resize it and try again.")
            image = ImageOps.exif_transpose(image).convert("RGBA")
            background = Image.new("RGBA", image.size, "white")
            background.alpha_composite(image)
            return background.convert("L")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError):
        raise ValueError(f"The {label} image could not be opened. Choose a valid scan.") from None


def save_supporting_images(aadhaar, licence, output):
    # Add section labels based on the two upload roles. They contain no extracted values.
    for image in (aadhaar, licence):
        image.thumbnail((2240, 1580))
    canvas = Image.new("L", (max(aadhaar.width, licence.width, 960) + 60,
                             aadhaar.height + licence.height + 270), 255)
    font = ImageFont.load_default(size=52)
    draw = ImageDraw.Draw(canvas)
    offset = 25
    for heading, image in (("AADHAAR SPECIMEN", aadhaar), ("DRIVING LICENCE SPECIMEN", licence)):
        draw.text((35, offset), heading, font=font, fill=0)
        canvas.paste(image, (30, offset + 82))
        offset += image.height + 120
    canvas.save(output)


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def excel_bytes(rows, flags):
    book = openpyxl.Workbook()
    drivers = book.active
    drivers.title = "Drivers"
    reviews = book.create_sheet("Flagged fields")
    for sheet, headers, records, widths in [
        (drivers, list(rows[0]), rows, [10, 18, 24, 19, 16, 12, 16, 18, 22, 16, 20, 17, 60]),
        (reviews, ["Driver", "Field", "Reason"], flags, [10, 25, 72]),
    ]:
        sheet.append(headers)
        for row_index, row in enumerate(records, 2):
            for col, header in enumerate(headers, 1):
                value = row.get(header)
                if value == "":
                    value = None
                cell = sheet.cell(row_index, col)
                if value is None:
                    continue
                if header in {"Date of birth", "Assessment date", "Licence expiry date"}:
                    cell.value = datetime.strptime(value, "%d-%m-%Y").date()
                    cell.number_format = "dd-mm-yyyy"
                elif header in {"Sr No", "Driver"}:
                    cell.value = int(value)
                else:
                    cell.value = value
                    cell.data_type = "s"
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        for cell, width in zip(sheet[1], widths):
            cell.font = Font(name="Calibri", color="FFFFFF", bold=True)
            cell.fill = PatternFill("solid", fgColor="203C54")
            sheet.column_dimensions[cell.column_letter].width = width
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        sheet.sheet_view.showGridLines = False
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


def register_path(raw_name):
    name = (raw_name or "").strip()
    if not name or name.casefold() == "default register":
        return "Default register", REGISTER
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,49}", name):
        raise ValueError("Use up to 50 letters, numbers, spaces, hyphens, or underscores for the workbook name.")
    for candidate in DATA_DIR.glob("register-*.xlsx"):
        existing = candidate.stem.removeprefix("register-")
        if existing.casefold() == name.casefold():
            return existing, candidate
    return name, DATA_DIR / f"register-{name}.xlsx"


def custom_path(raw_name):
    if not isinstance(raw_name, str):
        raise ValueError("Enter a name for the custom workbook.")
    name = raw_name.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,49}", name):
        raise ValueError("Use up to 50 letters, numbers, spaces, hyphens, or underscores for the workbook name.")
    for existing in DATA_DIR.glob("custom-*.xlsx"):
        if existing.stem.removeprefix("custom-").casefold() == name.casefold():
            return existing
    return DATA_DIR / f"custom-{name}.xlsx"


CUSTOM_STATUS_COLUMNS = ("Check status", "Reason")


def custom_headers(sheet):
    headers = list(next(sheet.values))
    return headers[:-2] if tuple(headers[-2:]) == CUSTOM_STATUS_COLUMNS else headers


def add_custom_status_columns(book):
    sheet = book["Forms"]
    headers = list(next(sheet.values))
    if tuple(headers[-2:]) == CUSTOM_STATUS_COLUMNS:
        return False
    first_status = len(headers) + 1
    for index, label in enumerate(CUSTOM_STATUS_COLUMNS, first_status):
        cell = sheet.cell(1, index, label)
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = PatternFill("solid", fgColor="203C54")
        sheet.column_dimensions[cell.column_letter].width = 19 if index == first_status else 60
    prior = {}
    if "Review results" in book.sheetnames:
        prior = {record: (status, reason) for record, status, reason in
                 book["Review results"].iter_rows(min_row=2, max_col=3, values_only=True)}
    for row in range(2, sheet.max_row + 1):
        status, reason = prior.get(row - 1, ("Needs review", "No previous review result was saved."))
        sheet.cell(row, first_status, status)
        sheet.cell(row, first_status + 1, reason)
    sheet.auto_filter.ref = sheet.dimensions
    return True


def write_custom_book(book, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with TemporaryDirectory(prefix="custom-", dir=path.parent) as work:
            staged = Path(work) / "form.xlsx"
            book.save(staged)
            staged.replace(path)
    except PermissionError:
        raise ValueError("Close the workbook in Excel and try again.") from None


def save_custom(workbook_path, headers, fields, status, reason):
    if workbook_path.exists():
        book = openpyxl.load_workbook(workbook_path)
        sheet = book["Forms"]
        if custom_headers(sheet) != headers:
            book.close()
            raise ValueError("This workbook has different columns. Choose a new workbook name for this form style.")
        flags = book["Flagged fields"]
    else:
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.title = "Forms"
        flags = book.create_sheet("Flagged fields")
        for target, names in ((sheet, headers), (flags, ["Record", "Field", "Reason"])):
            for index, label in enumerate(names, 1):
                cell = target.cell(1, index, label)
                cell.data_type = "s"
                cell.font = Font(color="FFFFFF", bold=True)
                cell.fill = PatternFill("solid", fgColor="203C54")
                target.column_dimensions[cell.column_letter].width = max(19, min(len(label) + 5, 54))
            target.freeze_panes = "A2"
        flags.column_dimensions["C"].width = 52
    if "Review results" not in book.sheetnames:
        summary = book.create_sheet("Review results")
        summary.append(["Record", "Status", "Reason"])
        summary.freeze_panes = "A2"
        summary.column_dimensions["A"].width = 12
        summary.column_dimensions["B"].width = 18
        summary.column_dimensions["C"].width = 62
        for cell in summary[1]:
            cell.font = Font(color="FFFFFF", bold=True)
            cell.fill = PatternFill("solid", fgColor="203C54")
        prior_flags = {int(record[0]) for record in list(flags.values)[1:] if record[0] is not None}
        for number in range(1, sheet.max_row):
            summary.append([number, "Needs review" if number in prior_flags else "Read successfully",
                            "See Flagged fields." if number in prior_flags else None])
    else:
        summary = book["Review results"]
    add_custom_status_columns(book)
    if "Field checks" in book.sheetnames:
        checks = book["Field checks"]
    else:
        checks = book.create_sheet("Field checks")
        checks.append(["Record", "Field", "Status", "Reason"])
        checks.freeze_panes = "A2"
        for cell, width in zip(checks[1], (12, 35, 19, 65)):
            cell.font = Font(color="FFFFFF", bold=True)
            cell.fill = PatternFill("solid", fgColor="203C54")
            checks.column_dimensions[cell.column_letter].width = width
    row = sheet.max_row + 1
    summary.append([row - 1, status, reason])
    sheet.cell(row, len(headers) + 1, status)
    sheet.cell(row, len(headers) + 2, reason or None)
    for index, (header, field) in enumerate(zip(headers, fields), 1):
        cell = sheet.cell(row, index, field["value"] or None)
        if field["value"]:
            cell.data_type = "s"
        checks.append([row - 1, header, field["status"], field["reason"]])
        checks.cell(checks.max_row, 2).data_type = "s"
        if field["status"] != "Verified":
            flags.append([row - 1, header, field["reason"]])
            flags.cell(flags.max_row, 2).data_type = "s"
    # An all-blank record still occupies a workbook row.
    if not any(field["value"] for field in fields):
        sheet.cell(row, 1).alignment = Alignment(vertical="top")
    sheet.auto_filter.ref = sheet.dimensions
    try:
        write_custom_book(book, workbook_path)
    finally:
        book.close()
    return row - 1


def custom_bytes(encoded, pdf):
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (TypeError, binascii.Error):
        raise ValueError("Choose a valid form file.") from None
    if not raw or len(raw) > (20 * 1024 * 1024 if pdf else MAX_IMAGE):
        raise ValueError("Choose an image up to 10 MB or a PDF up to 20 MB.")
    return raw


def read_custom_pages(raw, pdf, headers, node, *, reference=False, embedded=False, secret=""):
    with TemporaryDirectory(prefix="custom-form-") as directory:
        work = Path(directory)
        images = work / "pages"
        images.mkdir()
        if pdf:
            try:
                with pypdfium2.PdfDocument(raw) as document:
                    if not 1 <= len(document) <= 8:
                        raise ValueError("A custom form PDF must contain 1 to 8 pages.")
                    first = len(document) - (1 if len(document) == 2 else 2) if embedded else 0
                    for index in range(first, len(document)):
                        page = document[index]
                        try:
                            bitmap = page.render(scale=min(300 / 72, 3700 / max(page.get_size())), grayscale=True)
                            try:
                                bitmap.to_pil().save(images / f"{index}.png")
                            finally:
                                bitmap.close()
                        finally:
                            page.close()
            except pypdfium2.PdfiumError:
                raise ValueError("Choose an unlocked PDF that can be opened.") from None
        else:
            image = decode_image(raw, "the custom form")
            image.thumbnail((2800, 3700))
            image.save(images / "0.png")
        columns = work / "fields.json"
        columns.write_text(json.dumps(headers), encoding="utf-8")
        destination = work / "result.json"
        arguments = [node, str(ROOT / "custom_extract.cjs"), str(ROOT), str(images),
                     str(columns), str(destination), "reference" if reference else "form"]
        run = subprocess.run(arguments,
                             env=dict(os.environ, PADDLE_REVIEW_PYTHON=sys.executable, DRIVER_REFERENCE_KEY=secret),
                             cwd=ROOT, capture_output=True, timeout=360)
        if run.returncode:
            raise RuntimeError("The custom form reader could not finish. Check the file and try again.")
        return json.loads(destination.read_text(encoding="utf-8"))


def apply_driver_field_checks(headers, fields, driver):
    aliases = {
        "training centre location": "Location", "trainee full name": "Name", "aadhaar number": "Aadhaar number",
        "date of birth": "Date of birth", "gender": "Gender", "phone number": "Phone number",
        "assessment date": "Assessment date", "driving licence number": "Licence number",
        "licence type": "Licence type", "licence expiry date": "Licence expiry date",
    }
    record = driver["record"]
    checked = set()
    for index, header in enumerate(headers):
        label = header.casefold().replace("license", "licence")
        if re.fullmatch(r"sr\.?\s*(?:no\.?|number)|serial number", label):
            if re.fullmatch(r"\d+", fields[index]["value"]):
                fields[index].update(status="Verified", reason="Valid serial number on the form.")
                checked.add(index)
            continue
        source = next((field for alias, field in aliases.items() if label.startswith(alias)), None)
        if not source:
            continue
        checked.add(index)
        issues = list(dict.fromkeys(flag["Reason"] for flag in driver["flags"] if flag["Field"] == source))
        failed = any("is expired" in issue or "in the future" in issue for issue in issues)
        status = "Failed" if failed else "Needs review" if issues or not record.get(source) else "Verified"
        reason = " / ".join(issues)
        if not reason:
            if status != "Verified":
                reason = "The value could not be read reliably."
            elif source in {"Name", "Date of birth"}:
                reason = "Matches the required supporting documents."
            else:
                reason = "Passed the form field checks."
        fingerprint = fields[index].get("fingerprint")
        fields[index] = {"value": record.get(source) or "", "status": status, "reason": reason}
        if fingerprint:
            fields[index]["fingerprint"] = fingerprint
    return checked


def reference_kind(header):
    label = header.split(" (", 1)[0].strip().casefold().replace("license", "licence")
    patterns = {
        "name": r"(?:trainee |driver )?(?:full )?name",
        "dob": r"date of birth|dob",
        "gender": r"gender|sex",
        "licence": r"(?:driving )?licence (?:number|no\.?)|dl (?:number|no\.?)",
        "aadhaar": r"aadhaa?r\s*(?:number|no\.?|id)?",
    }
    return next((kind for kind, pattern in patterns.items() if re.fullmatch(pattern, label)), None)


def reference_value(field, kind):
    value = field["value"].casefold()
    if kind == "aadhaar":
        return field.get("fingerprint")
    if kind == "licence":
        normalized = re.sub(r"[\s-]", "", value)
        return normalized if re.fullmatch(r"[a-z]{2}\d{13}", normalized) else None
    if kind == "dob":
        value = re.sub(r"\s*[-/.]\s*", "-", value)
        for layout in ("%d-%m-%Y", "%Y-%m-%d", "%d %b %Y", "%d %B %Y"):
            try:
                return datetime.strptime(value, layout).date()
            except ValueError:
                continue
        return None
    return " ".join(value.split())


def apply_custom_field_checks(headers, fields, supporting, handled):
    for index, (header, field) in enumerate(zip(headers, fields)):
        kind = reference_kind(header)
        handled_by_driver = index in handled
        if handled_by_driver and (not kind or kind in {"name", "dob"}):
            continue
        value = field["value"]
        if not value:
            field.setdefault("status", "Needs review")
            field.setdefault("reason", "The value could not be read reliably.")
        elif not kind:
            field.update(status="Verified", reason="Read from the form.")
        elif not supporting:
            field.update(status="Needs review", reason="Read from the form. No supporting document was provided for this field.")
        elif not supporting[index]["value"]:
            field.update(status="Needs review", reason="The matching field could not be read on the supporting document.")
        elif reference_value(field, kind) is None or reference_value(supporting[index], kind) is None:
            field.update(status="Needs review", reason="The form or supporting value could not be checked reliably.")
        elif reference_value(field, kind) != reference_value(supporting[index], kind):
            field.update(status="Needs review", reason=mismatch_reason(header))
        else:
            field.update(status="Verified", reason="Matches the supporting document.")


def mismatch_reason(header):
    label = header.split(" (", 1)[0].strip()
    if label.casefold() in {"name", "full name", "trainee name", "trainee full name", "driver name"}:
        return "Name mismatch"
    return f"{label} mismatch"


def custom_review_reason(headers, fields, driver_reason=""):
    issues = []
    unreadable = {"The value could not be read reliably.", "The Aadhaar number could not be read reliably.",
                  "Missing or invalid form value", "Low OCR confidence on form"}
    many_unclear = sum(not field["value"] and field.get("reason") in unreadable for field in fields) > 3
    for header, field in zip(headers, fields):
        if field["status"] == "Verified":
            continue
        message = field["reason"]
        if many_unclear and not field["value"] and message in unreadable:
            continue
        label = header.split(" (", 1)[0].strip()
        if " differ" in message.casefold() or message.casefold().endswith(" mismatch"):
            text = mismatch_reason(header)
        elif message == "The value could not be read reliably.":
            text = f"{label} could not be read reliably"
        else:
            text = f"{label}: {message.rstrip('.')}"
        issues.append((0 if field["status"] == "Failed" else 1 if text == "Name mismatch" else 2, text))
    if many_unclear:
        issues.append((2, "Several details on the form were unclear"))
    for text in driver_reason.split(" · "):
        text = text.rstrip(".")
        if text and not (many_unclear and "on the form were unclear" in text):
            issues.append((1 if text == "Name mismatch" else 0, text))
    messages = list(dict.fromkeys(text for _, text in sorted(issues, key=lambda item: item[0])))
    return " · ".join(messages[:2]) + (" · See Field checks for more." if len(messages) > 2 else "")


def process_custom(data, node):
    if not isinstance(data, dict):
        raise ValueError("Choose a form to read.")
    mode = data.get("mode")
    headers = data.get("fields", [])
    if mode not in {"discover", "save"}:
        raise ValueError("Choose how to review the form.")
    path = None
    if mode == "save":
        if not isinstance(headers, list) or not 1 <= len(headers) <= 100 or any(
            not isinstance(field, str) or not 1 <= len(field.strip()) <= 80 for field in headers
        ):
            raise ValueError("Enter 1 to 100 column names, one per line and up to 80 characters each.")
        headers = [field.strip() for field in headers]
        if tuple(headers[-2:]) == CUSTOM_STATUS_COLUMNS:
            raise ValueError("The app adds Check status and Reason automatically. Remove those last two columns from the form labels.")
        keys = [re.sub(r"[^\w]", "", field.casefold()).replace("_", "") for field in headers]
        if not all(keys) or len(set(keys)) != len(headers):
            raise ValueError("Use a different name for each column.")
        path = custom_path(data.get("workbook"))
        if path.is_file():
            if data.get("newWorkbook"):
                raise ValueError("A workbook already has that name. Choose it from the list or enter a different name.")
            existing = openpyxl.load_workbook(path, read_only=True)
            try:
                if custom_headers(existing["Forms"]) != headers:
                    raise ValueError("This workbook has different columns. Choose a new workbook name for this form style.")
            finally:
                existing.close()
    else:
        headers = []
    raw = custom_bytes(data.get("file", ""), data.get("pdf"))
    secret = secrets.token_hex(32)
    result = read_custom_pages(raw, data.get("pdf"), headers, node, secret=secret)
    if path:
        driver_check = None
        driver_labels = " ".join(result["suggestions"]).casefold()
        if data.get("pdf") and all(label in driver_labels for label in (
            "training centre location", "driving licence number", "assessment date", "aadhaar number"
        )):
            try:
                driver_check = process_pdf(raw, node, parse_review_date(data.get("reviewDate") or date.today().isoformat()))
            except ValueError:
                # An unfamiliar packet is still available through general form reading.
                driver_check = None
        handled = apply_driver_field_checks(headers, result["fields"], driver_check) if driver_check else set()
        supporting = None
        if data.get("support"):
            reference = custom_bytes(data["support"], data.get("supportPdf"))
            supporting = read_custom_pages(reference, data.get("supportPdf"), headers, node,
                                           reference=True, secret=secret)["fields"]
        elif driver_check:
            supporting = read_custom_pages(raw, True, headers, node, reference=True,
                                           embedded=True, secret=secret)["fields"]
        apply_custom_field_checks(headers, result["fields"], supporting, handled)
        for field in result["fields"]:
            field.pop("fingerprint", None)
        issues = [field for field in result["fields"] if field["status"] != "Verified"]
        driver_status = driver_check["record"]["Check status"] if driver_check else None
        if driver_status in {"Failed", "Needs review"}:
            status = driver_status
            reason = custom_review_reason(headers, result["fields"], driver_check["record"]["Reason"])
        elif issues:
            status = "Needs review"
            reason = custom_review_reason(headers, result["fields"])
        else:
            status = "Verified"
            reason = ""
        result["status"], result["reason"] = status, reason
        result["recordCount"] = save_custom(path, headers, result["fields"], status, reason)
        result["workbook"] = path.stem.removeprefix("custom-")
    return result


def append_register(result, name="Default register"):
    name, register = register_path(name)
    rows, flags = [], []
    if register.exists():
        book = openpyxl.load_workbook(register, read_only=True)
        try:
            for sheet_name, records in (("Drivers", rows), ("Flagged fields", flags)):
                source = book[sheet_name].values
                headers = next(source)
                records.extend(dict(zip(headers, (
                    value.strftime("%d-%m-%Y") if isinstance(value, (date, datetime)) else value
                    for value in row
                ))) for row in source)
        finally:
            book.close()
    next_id = max((int(row["Sr No"]) for row in rows), default=0) + 1
    ids = {}
    for row in result["records"]:
        ids[str(row["Sr No"])] = str(next_id)
        rows.append({**row, "Sr No": next_id})
        next_id += 1
    flags.extend({**flag, "Driver": ids[str(flag["Driver"])]} for flag in result["flags"])
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="register-", dir=DATA_DIR) as scratch:
        staged = Path(scratch) / "driver-register.xlsx"
        staged.write_bytes(excel_bytes(rows, flags))
        try:
            staged.replace(register)
        except PermissionError:
            raise ValueError("Close the saved register in Excel, then review the documents again.") from None
    result["registerCount"] = len(rows)
    result["registerName"] = name
    return result


def parse_review_date(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise ValueError("Enter a valid review date.") from None


def prepare_images(packet, form, aadhaar, licence):
    packet.mkdir(parents=True)
    form.thumbnail((2800, 3700))
    form.save(packet / "form.png")
    save_supporting_images(aadhaar, licence, packet / "supporting-documents.png")


def prepare_pdf(packet, raw, name):
    with pypdfium2.PdfDocument(raw) as document:
        pages = len(document)
        if pages not in {2, 3, 4}:
            raise ValueError(f"{name}: use 2, 3, or 4 pages for one driver. Put the form first, then Aadhaar and the driving licence.")
        packet.mkdir(parents=True)
        filenames = ("form", "supporting-documents") if pages == 2 else (
            *(("form", "form-2") if pages == 4 else ("form",)), "aadhaar-page", "licence-page")
        for index, filename in enumerate(filenames):
            page = document[index]
            try:
                width, height = page.get_size()
                bitmap = page.render(scale=min(300 / 72, 3700 / max(width, height)), grayscale=True)
                try:
                    bitmap.to_pil().save(packet / (filename + ".png"))
                finally:
                    bitmap.close()
            finally:
                page.close()
        if pages > 2:
            with Image.open(packet / "aadhaar-page.png") as aadhaar, Image.open(packet / "licence-page.png") as licence:
                save_supporting_images(aadhaar.copy(), licence.copy(), packet / "supporting-documents.png")


def check_batch(archive):
    scans = {}
    pdfs = {}
    entries = archive.infolist()
    if len(entries) > 10000:
        raise ValueError("The ZIP contains too many entries. Remove unrelated files or split the archive.")
    for member in entries:
        name = member.filename.replace("\\", "/")
        parts = name.strip("/").split("/")
        if member.is_dir() or any(part.startswith(".") or part == "__MACOSX" for part in parts):
            continue
        pdf = re.fullmatch(r"driver[ -]?(\d+)(?: \(\d+\))?\.pdf", parts[-1], re.I)
        scan = len(parts) >= 2 and re.fullmatch(r"driver[ -]?(\d+)", parts[-2], re.I)
        role = re.fullmatch(r"(form|aadhaar|licence|license)\.(png|jpe?g|webp)", parts[-1], re.I)
        limit = 20 * 1024 * 1024 if pdf else MAX_IMAGE
        if member.file_size > limit:
            raise ValueError(f"{parts[-1]} exceeds the individual file size limit.")
        if pdf:
            driver = int(pdf[1])
            if driver < 1 or driver > 999999 or driver in pdfs or driver in scans:
                raise ValueError(f"Duplicate or invalid driver number: {driver}.")
            pdfs[driver] = member
        elif scan and role:
            driver = int(scan[1])
            key = role[1].lower().replace("license", "licence")
            if driver < 1 or driver > 999999 or driver in pdfs or key in scans.get(driver, {}):
                raise ValueError(f"Duplicate or invalid {key} for driver {driver}.")
            scans.setdefault(driver, {})[key] = member
        else:
            raise ValueError(f"Unexpected file {parts[-1]}. Check the ZIP naming instructions.")
    if not scans and not pdfs:
        raise ValueError("Include at least one driver packet in the ZIP.")
    if sum(member.file_size for member in entries) > MAX_BATCH:
        raise ValueError("The ZIP expands beyond 200 MB.")
    for driver, documents in scans.items():
        missing = {"form", "aadhaar", "licence"} - documents.keys()
        if missing:
            raise ValueError(f"Driver {driver} is missing {', '.join(sorted(missing))}.")
    return scans, pdfs


def run_review(scratch, image_root, node, review_date, batch=False, progress=None):
    output = scratch / "results"
    arguments = [node, str(ROOT / "validate_batch.cjs"), str(ROOT), str(image_root),
                 str(output), review_date]
    timeout = 360 + 180 * sum(folder.is_dir() for folder in image_root.iterdir()) if batch else 360
    environment = dict(os.environ, PADDLE_REVIEW_PYTHON=sys.executable)
    if progress:
        marker = scratch / "ocr-progress.txt"
        environment["PADDLE_REVIEW_PROGRESS"] = str(marker)
        with subprocess.Popen(arguments, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env=environment) as child:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    _, errors = child.communicate(timeout=2)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= deadline:
                        child.kill()
                        child.communicate()
                        raise subprocess.TimeoutExpired(arguments, timeout) from None
                    try:
                        completed = int(marker.read_text(encoding="ascii"))
                    except (OSError, ValueError):
                        completed = 0
                    progress(phase="ocr", completed=completed)
            result = subprocess.CompletedProcess(arguments, child.returncode, stderr=errors)
    else:
        result = subprocess.run(arguments, cwd=ROOT, capture_output=True, timeout=timeout, env=environment)
    if result.returncode != 0:
        for line in result.stderr.decode("utf-8", "replace").splitlines():
            if line.startswith("PDF_LAYOUT: "):
                raise ValueError(line.removeprefix("PDF_LAYOUT: "))
        raise RuntimeError("The text reader could not process these images. Check the setup or try sharper scans.")
    rows = read_csv(output / "driver_validation.csv")
    flags = read_csv(output / "flagged_fields.csv")
    return {"record": rows[0], "records": rows, "flags": flags, "secondReader": False,
            "workbook": base64.b64encode(excel_bytes(rows, flags)).decode("ascii")}


def process_batch(raw, node, review_date, progress=None):
    try:
        with ZipFile(BytesIO(raw)) as archive, TemporaryDirectory(prefix="driver-batch-") as directory:
            scans, pdfs = check_batch(archive)
            total = len(scans) + len(pdfs)
            if progress:
                progress(phase="preparing", completed=0, total=total)
            scratch = Path(directory)
            image_root = scratch / "images"
            for driver, documents in scans.items():
                packet = image_root / f"driver-{driver}"
                values = [decode_image(archive.read(documents[key]), f"driver {driver} {key}")
                          for key in ("form", "aadhaar", "licence")]
                prepare_images(packet, *values)
            for driver, member in pdfs.items():
                try:
                    prepare_pdf(image_root / f"driver-{driver}", archive.read(member), member.filename)
                except pypdfium2.PdfiumError:
                    raise ValueError(f"Driver {driver}'s PDF could not be opened.") from None
            for index, packet in enumerate(image_root.iterdir(), 1):
                save_crops(packet / "form.png", packet / "form-fields")
                if progress:
                    progress(completed=index)
            if progress:
                progress(phase="ocr", completed=0)
            return run_review(scratch, image_root, node, review_date, batch=True, progress=progress)
    except (BadZipFile, NotImplementedError):
        raise ValueError("Choose a valid ZIP archive without unsupported compression.") from None
    except RuntimeError as error:
        if "encrypted" in str(error).lower() or "password" in str(error).lower():
            raise ValueError("Use a ZIP archive without password protection.") from None
        raise


def batch_snapshot(job_id):
    with BATCH_JOBS_LOCK:
        job = BATCH_JOBS.get(job_id)
        return dict(job) if job else None


def start_batch(job_id, body, node, review_date, name):
    def update(**changes):
        with BATCH_JOBS_LOCK:
            BATCH_JOBS[job_id].update(changes)

    def finish():
        try:
            result = process_batch(body, node, review_date, progress=update)
            update(phase="saving", completed=len(result["records"]))
            append_register(result, name)
            update(state="saved", registerName=result["registerName"], registerCount=result["registerCount"])
        except (ValueError, RuntimeError) as error:
            update(state="error", error=str(error))
        except subprocess.TimeoutExpired:
            update(state="error", error="The batch exceeded the processing time limit. Try a smaller batch.")
        except Exception:
            update(state="error", error="The local review could not finish. No completed batch was reported.")
        finally:
            REVIEW_LOCK.release()

    with BATCH_JOBS_LOCK:
        if len(BATCH_JOBS) >= 32:
            BATCH_JOBS.pop(next(iter(BATCH_JOBS)))
        BATCH_JOBS[job_id] = {"jobId": job_id, "state": "running", "phase": "preparing",
                              "registerName": name, "completed": 0, "total": None}
    threading.Thread(target=finish, name="driver-batch", daemon=True).start()


def process_pdf(raw, node, review_date):
    with TemporaryDirectory(prefix="driver-pdf-") as directory:
        scratch = Path(directory)
        image_root = scratch / "images"
        packet = image_root / "driver-1"
        try:
            prepare_pdf(packet, raw, "Uploaded PDF")
        except pypdfium2.PdfiumError:
            raise ValueError("The PDF could not be opened. Choose an unlocked two-page PDF.") from None
        save_crops(packet / "form.png", packet / "form-fields")
        return run_review(scratch, image_root, node, review_date)


def process(data, node):
    if not isinstance(data, dict):
        raise ValueError("Submit the three scan images.")
    review_date = parse_review_date(data.get("reviewDate", ""))
    form = load_image(data.get("form"), "the filled form")
    aadhaar = load_image(data.get("aadhaar"), "Aadhaar")
    licence = load_image(data.get("licence"), "the driving licence")
    with TemporaryDirectory(prefix="driver-review-") as directory:
        scratch = Path(directory)
        image_root = scratch / "images"
        packet = image_root / "driver-1"
        prepare_images(packet, form, aadhaar, licence)
        save_crops(packet / "form.png", packet / "form-fields")
        return run_review(scratch, image_root, node, review_date)


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, node, **kwargs):
        self.node = node
        super().__init__(*args, **kwargs)

    def send_payload(self, status, body, content_type, filename=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' blob:; object-src 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, data):
        self.send_payload(status, json.dumps(data).encode(), "application/json; charset=utf-8")

    def do_GET(self):
        query = urlsplit(self.path)
        if query.path == "/api/batch-status":
            if self.headers.get("X-Driver-Review") != "1":
                self.send_json(403, {"error": "Open the review page to check batch progress."})
                return
            job_id = parse_qs(query.query).get("job", [""])[0]
            job = batch_snapshot(job_id)
            self.send_json(200 if job else 404, job or {"error": "This batch is no longer tracked. Check the saved workbook before uploading it again."})
            return
        if query.path in {"/api/register", "/api/registers", "/api/custom-book", "/api/custom-books", "/api/custom-columns"}:
            if self.headers.get("X-Driver-Review") != "1":
                self.send_json(403, {"error": "Download the register from the review page."})
                return
            if query.path == "/api/registers":
                names = sorted((p.stem.removeprefix("register-") for p in DATA_DIR.glob("register-*.xlsx")), key=str.casefold)
                self.send_json(200, {"names": ["Default register", *names]})
                return
            if query.path == "/api/custom-books":
                names = sorted(p.stem.removeprefix("custom-") for p in DATA_DIR.glob("custom-*.xlsx"))
                self.send_json(200, {"names": names})
                return
            try:
                name = parse_qs(query.query).get("name", [""])[0]
                register = custom_path(name) if query.path.startswith("/api/custom-") else register_path(name)[1]
            except ValueError as error:
                self.send_json(400, {"error": str(error)})
                return
            if not register.is_file():
                self.send_json(404, {"error": "This workbook has no records yet. Review a driver first."})
                return
            try:
                if query.path == "/api/custom-columns":
                    book = openpyxl.load_workbook(register, read_only=True)
                    try:
                        self.send_json(200, {"columns": custom_headers(book["Forms"])})
                    finally:
                        book.close()
                    return
                content = register.read_bytes()
            except PermissionError:
                self.send_json(409, {"error": "Close the register in Excel and try again."})
                return
            self.send_payload(200, content, EXCEL_TYPE, register.name)
            return
        if self.path not in ASSETS:
            self.send_error(404)
            return
        name, content_type = ASSETS[self.path]
        self.send_payload(200, (ROOT / name).read_bytes(), content_type + "; charset=utf-8")

    def do_POST(self):
        batch = self.path == "/api/batch"
        pdf = self.path == "/api/pdf"
        custom = self.path == "/api/custom"
        if self.path not in {"/api/review", "/api/batch", "/api/pdf", "/api/custom"}:
            self.send_error(404)
            return
        content_type = "application/zip" if batch else "application/pdf" if pdf else "application/json"
        if self.headers.get_content_type() != content_type or self.headers.get("X-Driver-Review") != "1":
            self.send_json(415, {"error": "Submit the scans using the review page."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        limit, limit_message = ((MAX_BATCH, "Choose a ZIP up to 200 MB.") if batch else
                                (20 * 1024 * 1024, "Choose a PDF up to 20 MB.") if pdf else
                                (60 * 1024 * 1024, "Choose images up to 10 MB or PDFs up to 20 MB each.") if custom else
                                (MAX_REQUEST, "Choose three images of up to 10 MB each."))
        if not 0 < length <= limit:
            self.send_json(413, {"error": limit_message})
            return
        job_id = None
        if batch:
            job_id = self.headers.get("X-Batch-Id") or secrets.token_hex(16)
            if not re.fullmatch(r"[a-fA-F0-9-]{20,64}", job_id):
                self.send_json(400, {"error": "The batch identifier was invalid."})
                return
            existing = batch_snapshot(job_id)
            if existing:
                self.send_json(202, existing)
                return
        if not REVIEW_LOCK.acquire(blocking=False):
            self.send_json(409, {"error": "A review is already running. Try again when it finishes."})
            return
        background = False
        try:
            self.connection.settimeout(120 if batch else 30)
            if custom:
                result = process_custom(json.loads(self.rfile.read(length)), self.node)
                public = ({key: result[key] for key in ("workbook", "recordCount")}
                          if "recordCount" in result else {"suggestions": result["suggestions"]})
                self.send_json(200, public)
                return
            name, _ = register_path(self.headers.get("X-Workbook-Name"))
            body = self.rfile.read(length)
            if batch:
                if len(body) != length:
                    raise ValueError("The ZIP upload was interrupted. Upload it again.")
                started = parse_review_date(self.headers.get("X-Review-Date"))
                start_batch(job_id, body, self.node, started, name)
                background = True
                self.send_json(202, batch_snapshot(job_id))
                return
            if pdf:
                result = process_pdf(body, self.node, parse_review_date(self.headers.get("X-Review-Date")))
            else:
                result = process(json.loads(body), self.node)
            append_register(result, name)
            self.send_json(200, {key: result[key] for key in ("registerName", "registerCount")})
        except (ValueError, UnicodeError) as error:
            self.send_json(400, {"error": str(error)})
        except subprocess.TimeoutExpired:
            self.send_json(504, {"error": "Processing timed out. Try smaller, sharper scans."})
        except RuntimeError as error:
            self.send_json(500, {"error": str(error)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except OSError:
            self.send_json(500, {"error": "The app could not start the local text reader."})
        finally:
            if not background:
                REVIEW_LOCK.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    node = os.environ.get("DRIVER_REVIEW_NODE") or shutil.which("node")
    if not node:
        sys.exit("Install Node.js and add it to PATH.")
    if find_spec("paddleocr") is None or find_spec("paddle") is None:
        sys.exit("PaddleOCR and PaddlePaddle are missing. Follow the setup guide.")
    handler = partial(Handler, node=node)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    except OSError as error:
        if error.errno not in {errno.EADDRINUSE, 10048} and getattr(error, "winerror", None) != 10048:
            raise
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    with server:
        url = f"http://127.0.0.1:{server.server_port}"
        print(f"Driver Review is running at {url}", flush=True)
        print("Keep this window open. If the browser does not open, paste the address above into Edge or Chrome.", flush=True)
        if not args.no_browser:
            threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
