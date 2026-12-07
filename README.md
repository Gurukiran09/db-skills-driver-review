# DB Skills Driver Review

Three local Windows implementations for the DB Skills OCR internship exercise. Each reads synthetic driver documents and produces Excel rows with review statuses and reasons.

| Project | Text reader | Field mapping | Setup |
| --- | --- | --- | --- |
| Tesseract | Tesseract.js, with optional Windows OCR assistance | Rules and patterns | [Tesseract instructions](tesseract/README.md) |
| PaddleOCR | PaddleOCR | Rules and patterns | [PaddleOCR instructions](paddleocr/README.md) |
| Driver Review AI | Windows OCR | Local character n-gram classifier, with optional Qwen2.5 3B | [AI review instructions](driver-review-ai/README.md) |

Open the project folder you want to run and follow its README. Use synthetic inputs. The workbooks export masked Aadhaar numbers and field-level review reasons.

The repository contains the code and the small English Tesseract language file. Install project dependencies locally. PaddleOCR and the optional Qwen mode obtain their models separately.
