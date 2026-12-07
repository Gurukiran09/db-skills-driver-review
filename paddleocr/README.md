# PaddleOCR Driver Review

This is the standalone PaddleOCR comparison project. It has separate workbooks and runs on port 8766 by default. The original Tesseract and Windows OCR project can still be run independently.

## Setup on Windows

Use 64-bit Python 3.12 and Node.js on PATH. Extract the project to a short folder path. PaddlePaddle's Windows package has deeply nested files. In PowerShell, from this project folder, run:

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install paddlepaddle==3.2.0 -i https://www.paddlepaddle.org.cn/packages/stable/cpu/
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -c "import paddle; paddle.utils.run_check()"
~~~

Double-click **Start Paddle Review.cmd** and open the address shown in its terminal. The first review downloads the PP-OCRv5 English models unless the inference weights are already available in the project's models folder. OCR inference runs locally. Use only the project's synthetic test forms.

## Review and export

- **Driver documents:** Upload three scans, a driver PDF, or a ZIP containing multiple driver packets. The archive and its expanded files must each fit within 200 MB. The PDF layouts and ZIP structure are described in the interface.
- **ZIP progress:** The page reports how many driver packets have been reviewed. Keep the local server running until the Excel save is confirmed. Refreshing the same tab after upload reconnects to the batch.
- **Custom form:** Upload a form, suggest or enter its column labels, optionally attach supporting evidence, and choose an existing or new workbook.
- **Saved reviews:** Inspect the status, form fields, and flags or download the selected Excel workbook. Workbooks are stored in this project's own data folder.

For a comparison, run the same packet set with the same review date and score each workbook independently against the same answer key. Use the actual extraction results when reporting accuracy. OCR reliability can differ between engines even when the validation rules are shared.

An optional Streamlit entry point is also included. After installing Streamlit into this project's environment, run:

~~~powershell
.\.venv\Scripts\python.exe -m streamlit run streamlit_app.py --server.address 127.0.0.1
~~~

Use one frontend at a time when writing to a workbook.

[Official PaddleOCR setup](https://www.paddleocr.ai/v3.5.0/en/quick_start.html)
