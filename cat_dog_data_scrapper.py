import requests
import pytesseract
import cv2
import numpy as np
from PIL import Image
from io import BytesIO
from datetime import datetime
from collections import defaultdict
import json
import re

# --------------------------------------------------
# CONFIG
# --------------------------------------------------

DOG_IMAGE_URL = (
    "https://image.petmd.com/files/inline-images/"
    "Dog%20Vaccine%20-%20PetMD%20Graphic%20Updated%202025.png"
)

CAT_IMAGE_URL = (
    "https://image.petmd.com/files/inline-images/"
    "Cat%20Vaccine%20-%20PetMD%20Graphic%20Updated%202025.png"
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}

pytesseract.pytesseract.tesseract_cmd = (
    r"C:\Program Files\Tesseract-OCR\tesseract.exe"
)

NOW = datetime.utcnow().isoformat() + "Z"

# PetMD week buckets
AGE_BUCKETS = {
    "6-8":  (6, 8),
    "10-12": (10, 12),
    "14-16": (14, 16)
}

# CAT normalization (because OCR misses week headers)
CAT_STANDARD_SCHEDULE = {
    "FVRCP": [(6, 8), (10, 12), (14, 16)],
    "FELV":  [(6, 8), (10, 12), (14, 16)],
    "RABIES": [(14, 16)]
}

# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def clean_vaccine_name(text: str) -> str:
    return text.replace("*", "").replace("**", "").strip()

def detect_age_bucket(line: str):
    key = line.replace(" ", "")
    for k, v in AGE_BUCKETS.items():
        if k in key:
            return v
    return None

def is_vaccine_line(line: str) -> bool:
    line = line.strip()

    if not line:
        return False

    # OCR junk
    if line.isdigit() or len(line) < 3:
        return False

    if line.isupper() and len(line) <= 3:
        return False

    # Sentences / instructions
    if re.search(r"[.:]", line):
        return False

    if re.search(
        r"\b(is|are|was|were|administered|depends|preventable|licensed|must-have)\b",
        line.lower()
    ):
        return False

    # Headers / branding
    if re.search(
        r"(weeks|vaccines|examinations|petmd|chewy)",
        line.lower()
    ):
        return False

    # Vaccine names are short noun phrases
    if len(line.split()) > 3:
        return False

    return True

# --------------------------------------------------
# OCR
# --------------------------------------------------

def extract_ocr_text(image_url: str) -> str:
    response = requests.get(image_url, headers=HEADERS, timeout=30)
    response.raise_for_status()

    image = Image.open(BytesIO(response.content)).convert("RGB")
    img = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    thresh = cv2.threshold(gray, 180, 255, cv2.THRESH_BINARY)[1]

    return pytesseract.image_to_string(thresh)

# --------------------------------------------------
# PARSER
# --------------------------------------------------

def parse_ocr_to_json(ocr_text: str, species: str):
    lines = [l.strip() for l in ocr_text.splitlines() if l.strip()]

    current_age = None
    current_category = None
    in_annual_section = False

    vaccine_data = defaultdict(lambda: {
        "display_name": None,
        "category": None,
        "age_doses": set(),
        "has_annual": False
    })

    for line in lines:
        # Annual
        if "annual" in line.lower():
            in_annual_section = True
            current_age = None
            continue

        # Age bucket
        age = detect_age_bucket(line)
        if age:
            current_age = age
            in_annual_section = False
            continue

        # Category
        if line.lower() == "core vaccines":
            current_category = "CORE"
            continue

        if line.lower() in ("lifestyle vaccines", "noncore vaccines"):
            current_category = "LIFESTYLE" if species == "DOG" else "NONCORE"
            continue

        # Vaccine
        if current_category and is_vaccine_line(line):
            display_name = clean_vaccine_name(line)
            vaccine_key = display_name.upper()

            entry = vaccine_data[vaccine_key]
            entry["display_name"] = display_name
            entry["category"] = current_category

            if in_annual_section:
                entry["has_annual"] = True
            elif current_age:
                entry["age_doses"].add(current_age)

    # --------------------------------------------------
    # BUILD JSON
    # --------------------------------------------------

    docs = []

    for vaccine_key, data in vaccine_data.items():
        age_ranges = sorted(data["age_doses"])

        # ---- CAT FIX (critical) ----
        if species == "CAT" and vaccine_key in CAT_STANDARD_SCHEDULE:
            if age_ranges:
                age_ranges = CAT_STANDARD_SCHEDULE[vaccine_key]

        doses = []
        for from_w, to_w in age_ranges:
            doses.append({
                "doseNumber": len(doses) + 1,
                "type": "AGE_BASED",
                "timing": {
                    "fromWeek": from_w,
                    "toWeek": to_w
                }
            })

        if data["has_annual"]:
            doses.append({
                "doseNumber": len(doses) + 1,
                "type": "ANNUAL"
            })

        timeline = None
        if age_ranges:
            timeline = {
                "unit": "WEEK",
                "range": {
                    "min": age_ranges[0][0],
                    "max": age_ranges[-1][1]
                }
            }

        docs.append({
            "id": f"PET_{species}_{vaccine_key}",
            "type": "petVaccineSchedule",
            "species": species,

            "vaccine": {
                "code": vaccine_key,
                "name": data["display_name"],
                "category": data["category"]
            },

            "timeline": timeline,
            "doses": doses,

            "createdAt": NOW,
            "updatedAt": NOW
        })

    return docs



def run_scraper(species: str):
    species = species.upper()

    if species == "DOG":
        text = extract_ocr_text(DOG_IMAGE_URL)
        return parse_ocr_to_json(text, "DOG")

    if species == "CAT":
        text = extract_ocr_text(CAT_IMAGE_URL)
        return parse_ocr_to_json(text, "CAT")

    raise ValueError(f"Unsupported species: {species}")

# --------------------------------------------------
# EXECUTION
# --------------------------------------------------

if __name__ == "__main__":
    # DOG
    dog_text = extract_ocr_text(DOG_IMAGE_URL)
    dog_data = parse_ocr_to_json(dog_text, "DOG")

    with open("dog_vaccine_schedule.json", "w", encoding="utf-8") as f:
        json.dump(dog_data, f, indent=2)

    print(f"✅ DOG vaccines generated: {len(dog_data)}")

    # CAT
    cat_text = extract_ocr_text(CAT_IMAGE_URL)
    cat_data = parse_ocr_to_json(cat_text, "CAT")

    with open("cat_vaccine_schedule.json", "w", encoding="utf-8") as f:
        json.dump(cat_data, f, indent=2)

    print(f"✅ CAT vaccines generated: {len(cat_data)}")
