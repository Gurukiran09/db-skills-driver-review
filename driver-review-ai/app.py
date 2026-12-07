"""Standalone local scan-to-Excel application."""

import argparse
import base64
import json
import os
import re
import secrets
import subprocess
import webbrowser
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit
from zipfile import BadZipFile, ZipFile

import pypdfium2
from openpyxl import Workbook
from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError

from extract import COMPACT_RUNTIME, FIELDS, MODEL, extract, normalized, parse_date, review, supporting_details
from field_classifier import classified_details

ROOT = Path(__file__).resolve().parent
FAST_REVIEW = os.environ.get("DRIVER_AI_FAST_REVIEW", "1") == "1"
REVIEW_LOCK = Lock()
JOB_LOCK = Lock()
JOBS = {}
MB = 1024 * 1024
ZIP_LIMIT = 100 * MB
EXPANDED_LIMIT = 200 * MB


def prepare_scan(image, path, retry=False, form=False):
    page = ImageOps.exif_transpose(image).convert("RGB")
    side = (2300 if form else 1900) if retry else 2400
    page.thumbnail((side, side))
    if retry:
        page = ImageOps.autocontrast(ImageOps.grayscale(page))
        if form:
            page = page.filter(ImageFilter.UnsharpMask(radius=2, percent=175, threshold=2))
    page.save(path, compress_level=1)
    return str(path)


def read_scans(paths):
    script = (ROOT / "read-scan.ps1").read_text(encoding="utf-8")
    result = subprocess.run([
        "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
        "& {" + script + "} -ImagesJson $env:DRIVER_AI_IMAGES",
    ], env=dict(os.environ, DRIVER_AI_IMAGES=json.dumps(paths)),
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    if result.returncode:
        raise ValueError("Windows could not read the scan. Check that English OCR is installed.")
    return json.loads(result.stdout)


def read_pdf(raw, folder, retry=False):
    try:
        with pypdfium2.PdfDocument(raw) as pdf:
            if len(pdf) not in (2, 3):
                raise ValueError("Use a two-page PDF with both IDs together, or a three-page PDF with one ID per page.")
            pages = []
            for index in range(len(pdf)):
                page = pdf[index]
                try:
                    side = (2300 if index == 0 else 1900) if retry else 2400
                    scale = side / max(page.get_size())
                    bitmap = page.render(scale=scale if retry else min(3, scale))
                    try:
                        pages.append(prepare_scan(bitmap.to_pil(), folder / f"page-{index}.png", retry, index == 0))
                    finally:
                        bitmap.close()
                finally:
                    page.close()
            pages = read_scans(pages)
            support = "\n".join(pages[1:])
            if len(pages) == 3:
                support = f"Aadhaar document:\n{pages[1]}\nDriving licence document:\n{pages[2]}"
            return pages[0], support
    except pypdfium2.PdfiumError as error:
        raise ValueError("The PDF could not be opened.") from error


def decode_upload(payload, key, megabytes):
    try:
        raw = base64.b64decode(payload.get(key, ""), validate=True)
    except (TypeError, ValueError) as error:
        raise ValueError("The upload could not be read.") from error
    if not 0 < len(raw) <= megabytes * 1024 * 1024:
        raise ValueError(f"Choose a nonempty file of up to {megabytes} MB for {key}.")
    return raw


def read_documents(payload, retry=False):
    with TemporaryDirectory(prefix="driver-ai-") as directory:
        folder = Path(directory)
        if payload.get("pdf"):
            form, support = read_pdf(decode_upload(payload, "pdf", 20), folder, retry)
        else:
            pages = []
            for key in ("form", "aadhaar", "licence"):
                try:
                    with Image.open(BytesIO(decode_upload(payload, key, 10))) as image:
                        pages.append(prepare_scan(image, folder / f"{key}.png", retry, key == "form"))
                except (UnidentifiedImageError, Image.DecompressionBombError) as error:
                    raise ValueError(f"The {key} image could not be opened.") from error
            form, aadhaar_scan, licence_scan = read_scans(pages)
            support = f"Aadhaar document:\n{aadhaar_scan}\nDriving licence document:\n{licence_scan}"

    return form, support


def review_text(driver, form, support, today, reread=None):
    if FAST_REVIEW:
        mapping, aadhaar, licence = classified_details(form, support)
        name = normalized(mapping.get("Name") or "")
        card_name = normalized(aadhaar["name"])
        agreeing_cards = bool(card_name and card_name == normalized(licence["name"]))
        retry_name = bool(name and agreeing_cards and name != card_name)
        form_dob = parse_date(mapping.get("Date of birth") or "")
        retry_dob = bool(form_dob and not parse_date(aadhaar["date_of_birth"]))
        if reread and (retry_name or retry_dob):
            try:
                alternate_form, alternate_aadhaar, _ = classified_details(*reread())
            except (ValueError, OSError, subprocess.SubprocessError):
                pass
            else:
                if retry_name and normalized(alternate_form.get("Name") or "") == card_name:
                    mapping["Name"] = alternate_form["Name"]
                    form = form + "\n" + alternate_form["Name"]
                if (retry_dob and card_name
                        and normalized(alternate_aadhaar["name"]) == card_name
                        and parse_date(alternate_aadhaar["date_of_birth"]) == form_dob):
                    aadhaar["date_of_birth"] = alternate_aadhaar["date_of_birth"]
    else:
        aadhaar, licence = supporting_details(support) if support.strip() else ({}, {})
        mapping = extract(form) if form.strip() else dict.fromkeys(FIELDS)
    return review({"sr_no": driver, "form_text": form, "aadhaar": aadhaar, "licence": licence}, mapping, today)


def workbook(results):
    book = Workbook()
    drivers = book.active
    drivers.title = "Drivers"
    drivers.append(["Sr No", *FIELDS, "Check status", "Reason"])
    issues = book.create_sheet("Flagged fields")
    issues.append(["Driver", "Field", "Reason"])
    for row, flags in results:
        drivers.append(row)
        for cell in drivers[drivers.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
        for field, reason in flags:
            issues.append([row[0], field, reason])
    result = BytesIO()
    book.save(result)
    return result.getvalue()


def process(payload):
    today = date.fromisoformat(payload["date"])
    form, support = read_documents(payload)
    return workbook([review_text(1, form, support, today, lambda: read_documents(payload, retry=True))])


def process_archive(raw, today, update):
    with ZipFile(BytesIO(raw)) as archive, TemporaryDirectory(prefix="driver-ai-batch-") as directory:
        folder = Path(directory)
        entries = archive.infolist()
        if len(entries) > 10000 or sum(item.file_size for item in entries) > EXPANDED_LIMIT:
            raise ValueError("Keep the expanded ZIP under 200 MB and at most 10,000 entries.")
        pdfs = sorted(
            (item for item in entries if not item.is_dir()
             and "__MACOSX" not in PurePosixPath(item.filename).parts
             and item.filename.lower().endswith(".pdf")),
            key=lambda item: [
                (1, int(part)) if part.isdecimal() else (0, part.casefold())
                for part in re.split(r"([0-9]+)", item.filename)
            ],
        )
        if not pdfs:
            raise ValueError("The ZIP must contain at least one driver PDF.")
        if any(not 0 < item.file_size <= 20 * MB or item.flag_bits & 1 for item in pdfs):
            raise ValueError("Every PDF must be under 20 MB and free of ZIP password protection.")
        update(total=len(pdfs))
        results = []
        for number, item in enumerate(pdfs, 1):
            try:
                pdf = archive.read(item)
                form, support = read_pdf(pdf, folder)
                results.append(review_text(number, form, support, today, lambda: read_pdf(pdf, folder, retry=True)))
            except ValueError as error:
                raise ValueError(f"{PurePosixPath(item.filename).name}: {error}") from error
            update(completed=number)
        return workbook(results)


def run_batch(job_id, raw, today):
    def update(**changes):
        with JOB_LOCK:
            JOBS[job_id].update(changes)

    try:
        result = process_archive(raw, today, update)
        update(state="ready", workbook=result)
    except (BadZipFile, NotImplementedError, RuntimeError, ValueError) as error:
        update(state="error", error=str(error) or "The ZIP could not be processed.")
    except (URLError, TimeoutError):
        update(state="error", error="The local AI model stopped responding. Restart it and try again.")
    except Exception:
        update(state="error", error="The batch could not finish. Try opening each PDF individually.")
    finally:
        REVIEW_LOCK.release()


class Handler(BaseHTTPRequestHandler):
    def send_data(self, status, data, content_type, download=False):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if download:
            self.send_header("Content-Disposition", 'attachment; filename="driver-ai-review.xlsx"')
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/":
            self.send_data(200, (ROOT / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif url.path == "/batch" and self.headers.get("X-Driver-AI") == "1":
            job_id = parse_qs(url.query).get("job", [""])[0]
            with JOB_LOCK:
                job = JOBS.get(job_id)
                snapshot = dict(job) if job else None
            if not snapshot:
                self.send_data(404, b"This batch is no longer available.", "text/plain")
            elif "download" in parse_qs(url.query) and snapshot.get("workbook"):
                self.send_data(200, snapshot["workbook"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", download=True)
            else:
                snapshot.pop("workbook", None)
                self.send_json(200, snapshot)
        else:
            self.send_error(404)

    def send_json(self, status, body):
        self.send_data(status, json.dumps(body).encode(), "application/json")

    def do_POST(self):
        if self.path not in {"/review", "/batch"} or self.headers.get("X-Driver-AI") != "1":
            self.send_error(403)
            return
        if not REVIEW_LOCK.acquire(blocking=False):
            self.send_data(409, b"A review is already running.", "text/plain")
            return
        handed_off = False
        try:
            size = int(self.headers.get("Content-Length", "0"))
            limit = ZIP_LIMIT if self.path == "/batch" else 41 * MB
            if not 0 < size <= limit:
                raise ValueError("The upload exceeds the supported size.")
            if self.path == "/batch":
                today = date.fromisoformat(self.headers.get("X-Review-Date", ""))
                raw = self.rfile.read(size)
                if len(raw) != size:
                    raise ValueError("The ZIP upload was interrupted.")
                job_id = secrets.token_urlsafe(24)
                with JOB_LOCK:
                    while len(JOBS) >= 4:
                        JOBS.pop(next(iter(JOBS)))
                    JOBS[job_id] = {"state": "running", "completed": 0, "total": None}
                Thread(target=run_batch, args=(job_id, raw, today), daemon=True).start()
                handed_off = True
                self.send_json(202, {"job": job_id})
                return
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError("The review request is invalid.")
            result = process(payload)
        except (URLError, TimeoutError):
            message = ("The local preview model is unavailable." if COMPACT_RUNTIME else
                       f"Start Ollama and install the model with ollama pull {MODEL}, then retry.")
            self.send_data(503, message.encode(), "text/plain")
        except (ValueError, KeyError) as error:
            self.send_data(400, str(error).encode(), "text/plain; charset=utf-8")
        except (OSError, subprocess.SubprocessError):
            self.send_data(500, b"The local document reader could not finish.", "text/plain")
        else:
            self.send_data(200, result, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", download=True)
        finally:
            if not handed_off:
                REVIEW_LOCK.release()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8771)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        url = f"http://127.0.0.1:{args.port}/"
        print(f"Driver Review AI is running at {url}", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        server.serve_forever()
