"""Streamlit frontend for the existing driver review pipeline."""

import base64
from datetime import date
import os
from pathlib import Path
import shutil
import subprocess

import openpyxl
import streamlit as st

import app as review

IMAGES = ["jpg", "jpeg", "png", "webp"]
NEW = "New workbook…"


def encoded(file, limit, label):
    if file is None:
        raise ValueError(f"Choose {label}.")
    if file.size > limit:
        raise ValueError(f"The file for {label} exceeds the size limit.")
    return base64.b64encode(file.getvalue()).decode("ascii")


def run_review(callback, message):
    if not review.REVIEW_LOCK.acquire(blocking=False):
        st.warning("Another review is running. Try again after it finishes.")
        return None
    try:
        node = os.environ.get("DRIVER_REVIEW_NODE") or shutil.which("node")
        if not node:
            raise ValueError("Node.js could not be found. Complete the project setup first.")
        with st.spinner(message):
            return callback(node)
    except (ValueError, RuntimeError) as error:
        st.error(str(error))
    except subprocess.TimeoutExpired:
        st.error("Processing timed out. Try smaller, sharper scans.")
    except OSError:
        st.error("The app could not read or save the local files.")
    finally:
        review.REVIEW_LOCK.release()
    return None


def workbook_names(prefix):
    return sorted((p.stem.removeprefix(prefix) for p in review.DATA_DIR.glob(f"{prefix}*.xlsx")),
                  key=str.casefold)


def download(path, key):
    if path.is_file():
        try:
            st.download_button("Download Excel", path.read_bytes(), file_name=path.name,
                               mime=review.EXCEL_TYPE, key=key)
        except OSError:
            st.warning("The workbook is unavailable. Close it in Excel and try again.")
    else:
        st.caption("The workbook will be available after the first review is saved.")


def driver_review(name, new, day, images, packet, node):
    name, target = review.register_path(name)
    if new and target.exists():
        raise ValueError("Choose the existing workbook or enter a different name.")
    if packet:
        pdf = Path(packet.name).suffix.lower() == ".pdf"
        limit = 20 * 1024 * 1024 if pdf else review.MAX_BATCH
        if packet.size > limit:
            raise ValueError("Choose a PDF up to 20 MB or a ZIP up to 200 MB.")
        process = review.process_pdf if pdf else review.process_batch
        result = process(packet.getvalue(), node, day)
    else:
        data = {
            key: encoded(upload, review.MAX_IMAGE, label)
            for key, upload, label in zip(("form", "aadhaar", "licence"), images,
                                          ("the filled form", "Aadhaar", "the driving licence"))
        }
        result = review.process({**data, "reviewDate": day}, node)
    return review.append_register(result, name)


def driver_workflow():
    selected = st.selectbox("Save to workbook", ["Default register", *workbook_names("register-"), NEW],
                            key="driver_workbook")
    name = (st.text_input("New workbook name", max_chars=50, key="driver_name").strip()
            if selected == NEW else selected)
    day = st.date_input("Review date", value=date.today(), key="driver_day").isoformat()
    method = st.radio("Upload format", ["Three images", "PDF or ZIP"], horizontal=True)
    images, packet = (), None
    if method == "Three images":
        images = (
            st.file_uploader("Filled driver form", type=IMAGES, key="driver_form"),
            st.file_uploader("Aadhaar", type=IMAGES, key="driver_aadhaar"),
            st.file_uploader("Driving licence", type=IMAGES, key="driver_licence"),
        )
    else:
        packet = st.file_uploader("Driver PDF or batch ZIP", type=["pdf", "zip"], key="driver_packet")
        st.caption("Use one driver per PDF or a ZIP containing multiple driver packets.")
    if st.button("Review and save", type="primary", key="driver_save"):
        if not name:
            st.error("Enter a workbook name.")
        elif method == "PDF or ZIP" and packet is None:
            st.error("Choose a driver PDF or batch ZIP.")
        else:
            result = run_review(lambda node: driver_review(name, selected == NEW, day, images, packet, node),
                                "Reading and saving the documents…")
            if result:
                st.success(f"Saved to {result['registerName']}. {result['registerCount']} records in this workbook.")
    if name:
        try:
            download(review.register_path(name)[1], "driver_download")
        except ValueError as error:
            st.error(str(error))


def load_custom_columns():
    name = st.session_state.custom_workbook
    if name == NEW:
        return
    try:
        book = openpyxl.load_workbook(review.custom_path(name), read_only=True)
        try:
            st.session_state.custom_columns = "\n".join(review.custom_headers(book["Forms"]))
        finally:
            book.close()
    except OSError:
        st.warning("The workbook could not be opened.")


def custom_review(mode, form, support, fields, name, new, day, node):
    pdf = form is not None and Path(form.name).suffix.lower() == ".pdf"
    payload = {
        "mode": mode, "pdf": pdf, "fields": fields, "workbook": name, "newWorkbook": new,
        "reviewDate": day,
        "file": encoded(form, 20 * 1024 * 1024 if pdf else review.MAX_IMAGE, "the form"),
    }
    if support is not None and mode == "save":
        support_pdf = Path(support.name).suffix.lower() == ".pdf"
        payload.update(
            support=encoded(support, 20 * 1024 * 1024 if support_pdf else review.MAX_IMAGE,
                            "the supporting document"),
            supportPdf=support_pdf,
        )
    return review.process_custom(payload, node)


def custom_workflow():
    selected = st.selectbox("Save to workbook", [NEW, *workbook_names("custom-")],
                            key="custom_workbook", on_change=load_custom_columns)
    name = (st.text_input("New workbook name", max_chars=50, key="custom_name").strip()
            if selected == NEW else selected)
    form = st.file_uploader("Form image or PDF", type=[*IMAGES, "pdf"], key="custom_form")
    support = st.file_uploader("Supporting document (optional)", type=[*IMAGES, "pdf"],
                               key="custom_support")
    day = st.date_input("Review date", value=date.today(), key="custom_day").isoformat()
    if st.button("Suggest columns", key="custom_suggest"):
        result = run_review(lambda node: custom_review("discover", form, None, [], "", False, day, node),
                            "Reading the field labels…")
        if result and result["suggestions"]:
            existing = st.session_state.get("custom_columns", "").splitlines()
            st.session_state.custom_columns = "\n".join(dict.fromkeys(existing + result["suggestions"]))
            st.info("Check the suggested labels before saving.")
        elif result:
            st.info("No clear labels were found. Enter the labels from the form.")
    columns = st.text_area("Excel columns", key="custom_columns", help="Enter one field label per line.")
    if st.button("Review and save", type="primary", key="custom_save"):
        fields = [line.strip() for line in columns.splitlines() if line.strip()]
        if not name or not fields:
            st.error("Choose a workbook and enter at least one Excel column.")
        else:
            result = run_review(
                lambda node: custom_review("save", form, support, fields, name, selected == NEW, day, node),
                "Reading and saving the form…",
            )
            if result:
                st.success(f"Saved to {result['workbook']}. {result['recordCount']} records in this workbook.")
    if name:
        try:
            download(review.custom_path(name), "custom_download")
        except ValueError as error:
            st.error(str(error))


st.set_page_config(page_title="Driver Review · PaddleOCR", layout="centered")
st.title("Driver review · PaddleOCR")
st.caption("Upload documents and save the results to Excel. Review statuses and reasons are in the workbook.")
mode = st.radio("Form type", ["Driver documents", "Custom form"], horizontal=True)
if mode == "Driver documents":
    driver_workflow()
else:
    custom_workflow()
