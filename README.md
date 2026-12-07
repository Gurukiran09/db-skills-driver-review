# Driver Document Review

A tool that turns driver registration forms into structured Excel records. It reads the details on each form, checks them against supporting documents, and flags records that need a closer look.

**Technologies:** Python, JavaScript, HTML, and CSS.

## How it works

1. Upload the completed driver registration form, Aadhaar card, and driving licence through the web page as separate scans or as a PDF. Use a ZIP to review multiple driver packets in one batch.
2. The tool reads the scans and puts values such as name, date of birth, assessment date, and licence number into the corresponding Excel columns.
3. It cross-checks identity details, validates dates and licence information, and masks Aadhaar numbers in the export. Unreadable fields stay blank and are flagged for review.
4. Download the Excel workbook. It includes the driver records, a status (**Verified**, **Needs review**, or **Failed**), and reasons for flagged fields.

## Versions and setup

| Version | How it fills Excel | Setup |
| --- | --- | --- |
| Driver Review (Tesseract) | Tesseract reads the scans, and rules assign the values to columns. | [Run instructions](driver-review-tesseract/README.md) |
| Driver Review (PaddleOCR) | PaddleOCR reads the scans, and rules assign the values to columns. | [Run instructions](driver-review-paddleocr/README.md) |
| Driver Review (AI) | Windows OCR reads the scans, and a local classifier assigns the values to columns. | [Run instructions](driver-review-ai/README.md) |

Follow the run instructions for your chosen version, then open the URL shown at startup to use the web page.

## Dataset

[Download dataset.zip](dataset.zip). It contains 20 synthetic two-page PDFs. Each PDF has a completed driver registration form on page 1 and supporting Aadhaar and driving licence specimens on page 2.

The dataset includes two blurred forms, two tilted forms, and two handwritten forms, along with varied date formats, licence expiry cases, and a name mismatch.

Upload the ZIP to test the full batch, or extract it and upload one PDF to test a single record.
