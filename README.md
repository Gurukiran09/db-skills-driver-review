# Driver Document Review

A tool that turns driver registration forms into structured Excel records. It reads the details on each form, checks them against supporting documents, and flags records that need a closer look.

**Project environment:** Visual Studio Code with a PowerShell terminal. The interface opens in a web browser.

## How it works

1. Upload the completed driver registration form, Aadhaar card, and driving licence through the web page as separate scans or as a PDF. Use a ZIP to review multiple driver packets in one batch.
2. The tool reads the scans and puts values such as name, date of birth, assessment date, and licence number into the corresponding Excel columns.
3. It cross-checks identity details, validates dates and licence information, and masks Aadhaar numbers in the export. Unreadable fields stay blank and are flagged for review.
4. Download the Excel workbook. It includes the driver records, a status (**Verified**, **Needs review**, or **Failed**), and reasons for flagged fields.

## Versions and setup

| Version | How it fills Excel | Setup |
| --- | --- | --- |
| Tesseract | Tesseract reads the scans, and rules assign the values to columns. | [Run instructions](tesseract/README.md) |
| PaddleOCR | PaddleOCR reads the scans, and rules assign the values to columns. | [Run instructions](paddleocr/README.md) |
| Driver Review AI | Windows OCR reads the scans, and a local classifier assigns the values to columns. | [Run instructions](driver-review-ai/README.md) |

Open the folder for your chosen version in Visual Studio Code. Follow its README in the PowerShell terminal, then open the URL shown in the terminal to use the web page.
