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

[Download dataset.zip](dataset.zip). It contains **20 synthetic driver packets**, one two-page PDF per driver.

- **Page 1** contains the completed driver registration form. It includes the training centre, trainee name, Aadhaar number, date of birth, gender, phone number, assessment date, driving licence number, licence class, and licence expiry date.
- **Page 2** contains the supporting Aadhaar and driving licence specimens used to cross-check the form details.

### Test cases

| Case | Count | Driver numbers |
| --- | ---: | --- |
| Blurred registration form | 2 | 14, 15 |
| Tilted registration form | 2 | 16, 17 |
| Handwritten registration form | 2 | 18, 19 |
| Written month names in dates | 2 examples | 7, 13 |
| Expired licence | 1 | 12 |
| Licence expiration within 90 days of assessment | 1 | 13 |
| Name mismatch across documents | 1 | 20 |

Some cases overlap. Driver 13, for example, tests date recognition and the expiry warning.

Upload the ZIP to review all 20 packets in one batch, or extract it and upload one PDF to test a single record.
