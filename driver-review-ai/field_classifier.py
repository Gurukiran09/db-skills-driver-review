"""Fast local text classification using character n-gram nearest neighbours."""

import math
import re
from collections import Counter
from functools import lru_cache

from extract import FIELDS, card_sections, normalized

EXAMPLES = {
    "Location": ("training centre location", "training center", "centre name", "location"),
    "Name": ("trainee full name", "full name", "driver name", "name", "name of driver"),
    "Aadhaar number": ("aadhaar number", "aadhaar no", "aadhar number", "uid number"),
    "Date of birth": ("date of birth", "dob", "birth date"),
    "Gender": ("gender", "sex"),
    "Phone number": ("phone number", "mobile number", "contact no", "telephone number"),
    "Assessment date": ("assessment date", "date of assessment", "test date"),
    "Licence number": ("driving licence number", "driver license number", "dl no", "licence no"),
    "Licence type": ("licence type class", "licence type", "license class", "class of vehicle"),
    "Licence expiry date": ("licence expiry date", "license expiration date", "valid till", "valid until"),
    "Ignore": ("sr no", "serial number", "trainee signature", "illustrated portrait", "specimen"),
}


def vector(line):
    clean = re.sub(r"^\d+\s*[.)]\s*", "", line.casefold())
    clean = re.sub(r"\([^)]*\)", "", clean)
    clean = " ".join(re.findall(r"[a-z]+", clean))
    if not clean:
        return {}
    padded = " " + clean + " "
    grams = Counter(padded[i:i + size] for size in (2, 3) for i in range(len(padded) - size + 1))
    length = math.sqrt(sum(weight * weight for weight in grams.values()))
    return {gram: weight / length for gram, weight in grams.items()}


VECTORS = [(label, vector(example)) for label, phrases in EXAMPLES.items() for example in phrases]


@lru_cache(maxsize=256)
def classify(label):
    query = vector(label)
    scores = {}
    for field, example in VECTORS:
        score = sum(weight * query.get(gram, 0) for gram, weight in example.items())
        scores[field] = max(score, scores.get(field, 0))
    (best, score), (_, runner_up), *_ = sorted(scores.items(), key=lambda item: -item[1])
    return best if score >= 0.72 and score - runner_up >= 0.09 else None


def read_fields(transcript, allowed):
    lines = [line.strip() for line in transcript.splitlines() if line.strip()]
    fields = {}
    for index, line in enumerate(lines):
        label, delimiter, inline = line.partition(":")
        if len(label) > 75:
            continue
        field = classify(label)
        if field not in allowed:
            continue
        following = lines[index + 1] if index + 1 < len(lines) else ""
        candidate = inline.strip() if delimiter else ""
        if not candidate and following and not classify(following.partition(":")[0]):
            candidate = following
        if not candidate or re.search(r"(?i)\b(?:portra\w*|specimen|signature)\b", candidate):
            continue
        previous = fields.get(field, candidate)
        fields[field] = candidate if normalized(previous) == normalized(candidate) else ""
    return fields


def classified_details(form, support):
    form_fields = read_fields(form, FIELDS)
    cards = card_sections(support)
    aadhaar = read_fields(cards.get("aadhaar", ""), {"Name", "Date of birth"})
    licence = read_fields(cards.get("licence", ""), {"Name", "Licence number"})
    return (
        {field: form_fields.get(field) for field in FIELDS},
        {"name": aadhaar.get("Name", ""), "date_of_birth": aadhaar.get("Date of birth", "")},
        {"name": licence.get("Name", ""), "number": licence.get("Licence number", "")},
    )
