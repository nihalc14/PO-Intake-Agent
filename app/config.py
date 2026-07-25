import os

from dotenv import load_dotenv

load_dotenv()

MATCH_THRESHOLD = float(os.environ.get("MATCH_THRESHOLD", "0.7"))
ACCOUNT_MATCH_THRESHOLD = float(os.environ.get("ACCOUNT_MATCH_THRESHOLD", "0.8"))
TOTAL_VARIANCE_TOLERANCE = float(os.environ.get("TOTAL_VARIANCE_TOLERANCE", "0.005"))
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

TIER_DISCOUNTS = {
    "standard": 0.0,
    "preferred": 0.05,
    "premium": 0.10,
}

ESCALATION_ATTR_PRIORITY = ["size", "material", "thread_type", "pressure_rating", "schedule"]
