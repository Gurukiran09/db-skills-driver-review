# Driver Document Review

A local browser application for checking a single driver or a batch of up to 20 drivers. For an individual review, upload three JPEG, PNG, or WebP images of up to 10 MB each. Include the full form, the Aadhaar side with the name and date of birth, and the driving licence side with the name.

## Start on this computer

Extract the entire ZIP with **Extract All**, then open the extracted folder and double-click **Start Driver Review.cmd**. Keep the terminal open while using the app. If a browser window does not open automatically, copy the address printed in the terminal into Edge or Chrome. It is usually `http://127.0.0.1:8765`. Press Ctrl+C in the terminal to stop it.

## Setup from source without the bundled runtime

Install Python 3.11 or later and Node.js 22 or later. Open PowerShell in the extracted app folder and run:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm install
.\.venv\Scripts\python.exe app.py
```

The app uses the bundled English Tesseract model. Windows OCR is also used if an available language is configured. If the secondary reader is unavailable, the app displays that in the result.

## Review and export

1. Choose the filled driver form, Aadhaar, and driving licence scans.
2. Review the date shown. It defaults to today and is used to check the assessment and licence expiry dates.
3. Select **Review documents**. Check the save confirmation on the website. The status, reason, and field details are in Excel.
4. Select **Download selected workbook** to download the cumulative results and field-level review list for the selected workbook.

## Upload one PDF

Under **Upload a PDF or ZIP**, choose a PDF of up to 20 MB containing one driver. Select **Review files**. The accepted layouts are:

- Two pages: form, then Aadhaar and driving licence together.
- Three pages: form, Aadhaar, driving licence.
- Four pages: form page 1, form page 2, Aadhaar, driving licence.

## Review a batch

Upload one ZIP under **Upload a PDF or ZIP** and select **Review files**. The same review date applies to all drivers in the batch.

- For image packets, create a folder for each driver, such as `driver-1`, containing `form.png`, `aadhaar.png`, and `licence.png`. JPEG and WebP also work. Zip the driver folders together.
- The original project ZIP with files named `driver 1.pdf`, `driver 2.pdf`, and so on also works. Each PDF should use one of the layouts above.
- A batch can contain up to 20 distinct driver numbers and 200 MB of files. The app reads the ZIP locally.

## Saved Excel register

Before reviewing a file, choose a workbook in **Save to**. **Default register** saves to `data/driver-register.xlsx`. To start another workbook, choose **New workbook…**, enter a name, and process the next upload. That first completed review creates `data/register-<name>.xlsx`. You can switch back to any saved workbook later.

Completed reviews append to the selected workbook, including reviews that need attention or failed a rule. The **Flagged fields** tab uses the same sequential register numbers as the driver rows within each workbook. Closing or restarting the app keeps the workbooks. Keep the workbook in the app folder closed in Excel while processing a new upload.

The default register starts empty. The app does not import outside workbooks. A new review adds a new row, so reviewing the same driver again creates another entry.

## Use a different form layout

Select **Custom form** and choose an image or a PDF of up to eight pages. Select **Suggest columns** or type the field labels, one per line. Check the list before saving. The **Forms** tab has the columns you confirm, followed by **Check status** and **Reason**. A separate **Flagged fields** tab lists values that need attention.

Choose **New workbook…** or an existing workbook for each upload. Choosing an existing custom workbook loads its saved columns. Forms with the same columns append to it. If the layout differs, choose **New workbook…** and enter a unique name. The website confirms the save. Excel contains the status, reason, and **Field checks** tab. Supporting scans are used to check name, date of birth, gender, Aadhaar number, and driving licence number. Other fields are read and checked from the form itself. The Aadhaar number is masked in the workbook.

The form supplies the exported values. The app checks the name against both supporting scans and the date of birth against Aadhaar. If a reliably read form name differs, Excel keeps the form name and marks the row Needs review with Name mismatch. Uncertain values stay blank and the review list explains why. Aadhaar is masked in the output. The app runs on loopback and keeps uploaded images in temporary storage for the duration of the review.

The internship answer key is separate and is used to measure accuracy after processing. It is not an input to this application.

The included English model comes from [Tesseract tessdata_fast](https://github.com/tesseract-ocr/tessdata_fast) under Apache License 2.0.
