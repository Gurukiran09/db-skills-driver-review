# Driver Review AI

A standalone Windows application for testing model-based assignment of OCR text to Excel columns. Windows OCR reads the scans. A local character n-gram classifier identifies field labels from labelled examples, then the app checks the adjacent values and exports them. Upload separate scans, a driver PDF, or a ZIP of driver PDFs. Each review returns a workbook with the Drivers and Flagged fields sheets.

On the computer where the Desktop preview was installed, **Start Preview on This PC.cmd** starts the fast review. **Start 3B Review on This PC.cmd** opens the earlier Qwen2.5 3B review on a separate port for comparison. Use the same method for every form in a scored comparison.

## Run on Windows

1. Install 64-bit Python 3.12 and English OCR in Windows Language settings.
2. Double-click **Start Driver Review AI.cmd**. It creates its Python environment and opens the local app at http://127.0.0.1:8771/.
3. Upload the form, Aadhaar and driving licence scans (up to 10 MB each), or choose **One single file** for a PDF or ZIP. Each PDF can be up to 20 MB. Use one form page followed by a page containing both IDs or two separate ID pages. A ZIP can be up to 100 MB and 200 MB when expanded.
4. Select **Review and download Excel**. A ZIP shows progress and combines all driver rows into one workbook, in filename order. Keep the app running until the download completes.

Use synthetic documents for the internship. Review runs on this computer. The app checks that each selected value appears in the transcript, then applies format and supporting-document checks. Presence in the transcript cannot prove the model chose the correct column, so compare the Excel output against the answer sheet when scoring accuracy.

For the optional generative review on another PC, install [Ollama for Windows](https://ollama.com/download/windows), run `ollama pull qwen2.5:3b`, set `$env:DRIVER_AI_FAST_REVIEW = '0'` in PowerShell, and launch `app.py` with the project environment.

The licence-number check can correct OCR confusions between O and zero or I and one in digit positions when independently read numbers on the form and supporting licence agree. It flags a mismatch when the two readable numbers differ.

Date of birth, assessment date and licence expiry date export as DD-MM-YYYY. The app accepts day-first numeric dates, year-first numeric dates and day-first dates with English month names. Invalid or unreadable dates are flagged.
