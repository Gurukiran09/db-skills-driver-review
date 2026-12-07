"""Run PaddleOCR locally and adapt recognized spans to the review pipeline."""

import contextlib
import json
import os
from pathlib import Path
import sys

from PIL import Image

MODELS = Path(__file__).resolve().parent / "models"


def configure_worker_cache():
    cache = MODELS / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("PADDLE_PDX_CACHE_HOME", str(cache))
    if sys.platform == "win32":
        # Use the Windows-tested inference path for Paddle's oneDNN kernels.
        os.environ.setdefault("FLAGS_enable_pir_api", "0")
        # Paddle 3.2 creates a dataset cache under expanduser("~") during import.
        # Isolate that lookup in this worker process only.
        os.environ["USERPROFILE"] = str(cache)
    if all((MODELS / name / "inference.yml").is_file() for name in
           ("PP-OCRv5_mobile_det_infer", "en_PP-OCRv5_mobile_rec_infer")):
        os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")


def create_engine(ocr_class, accelerated=True):
    detection = "PP-OCRv5_mobile_det"
    recognition = "en_PP-OCRv5_mobile_rec"
    local = {}
    for parameter, model in (("text_detection_model_dir", detection),
                             ("text_recognition_model_dir", recognition)):
        directory = MODELS / f"{model}_infer"
        if (directory / "inference.yml").is_file():
            local[parameter] = str(directory)
    return ocr_class(
        device="cpu", text_detection_model_name=detection, text_recognition_model_name=recognition,
        use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False,
        enable_mkldnn=accelerated, cpu_threads=4, text_det_limit_side_len=1280, text_det_limit_type="max",
        **local,
    )


def output_for_spans(spans, width, height):
    rows = [f"1\t1\t0\t0\t0\t0\t0\t0\t{width}\t{height}\t-1\t"]
    content = []
    # PaddleOCR returns text-line spans. Keep each span independently scored.
    for index, (text, score, box) in enumerate(spans, 1):
        text = " ".join(str(text).split())
        if not text:
            continue
        left, top, right, bottom = map(int, box)
        rows.append(f"5\t1\t1\t1\t{index}\t1\t{left}\t{top}\t{max(1, right - left)}\t"
                    f"{max(1, bottom - top)}\t{float(score) * 100:.2f}\t{text}")
        content.append(text)
    return {"tsv": "\n".join(rows), "text": "\n".join(content)}


def main():
    channel = sys.stdout
    engine = None
    accelerated = True
    for request in sys.stdin:
        try:
            payload = json.loads(request)
            # Libraries may log during initialization or inference. Keep stdout for replies.
            with contextlib.redirect_stdout(sys.stderr):
                if engine is None:
                    configure_worker_cache()
                    import numpy as np
                    from paddleocr import PaddleOCR
                with Image.open(payload["image"]) as source:
                    image = source.convert("RGB")
                rect = payload.get("rectangle")
                if rect:
                    left, top = rect["left"], rect["top"]
                    image = image.crop((left, top, left + rect["width"], top + rect["height"]))
                pixels = np.asarray(image)[:, :, ::-1].copy()
                try:
                    if engine is None:
                        engine = create_engine(PaddleOCR, accelerated)
                    result = next(iter(engine.predict(pixels)), None)
                except (RuntimeError, NotImplementedError) as error:
                    if not accelerated:
                        raise
                    print(f"PaddleOCR: accelerated inference failed, using standard CPU inference: {error}",
                          file=sys.stderr)
                    accelerated = False
                    engine = create_engine(PaddleOCR, accelerated)
                    result = next(iter(engine.predict(pixels)), None)
                spans = [] if result is None else zip(result["rec_texts"], result["rec_scores"], result["rec_boxes"])
                data = output_for_spans(spans, *image.size)
            reply = {"data": data}
        except Exception as error:
            print(f"PaddleOCR: {type(error).__name__}: {error}", file=sys.stderr)
            reply = {"error": "PaddleOCR could not initialize or read the image. Check the project setup and model downloads."}
        print(json.dumps(reply), file=channel, flush=True)


if __name__ == "__main__":
    main()


