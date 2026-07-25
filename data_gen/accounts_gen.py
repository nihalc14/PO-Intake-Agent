"""Generates synthetic buyer accounts with aliases and price tiers."""
import json
from pathlib import Path

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"

# Each account: canonical_name (as it should resolve), ship_to_address,
# price_tier, and alias spellings a buyer might actually print on a PO
# (abbreviations, punctuation variants, DBA names, legal-suffix variants).
ACCOUNTS = [
    {
        "account_id": "acct_001",
        "canonical_name": "Riverside Mechanical Contractors LLC",
        "ship_to_address": "4820 Industrial Pkwy, Riverside, CA 92501",
        "price_tier": "preferred",
        "aliases": ["Riverside Mechanical", "Riverside Mechanical Contractors"],
    },
    {
        "account_id": "acct_002",
        "canonical_name": "Coastal Plumbing Supply Inc.",
        "ship_to_address": "1190 Harbor Blvd, Long Beach, CA 90802",
        "price_tier": "standard",
        "aliases": ["Coastal Plumbing Supply", "Coastal Plumbing Supply, Incorporated"],
    },
    {
        "account_id": "acct_003",
        "canonical_name": "Summit Industrial Piping Co.",
        "ship_to_address": "77 Quarry Rd, Denver, CO 80216",
        "price_tier": "premium",
        "aliases": ["Summit Industrial Piping", "Summit Piping Co"],
    },
    {
        "account_id": "acct_004",
        "canonical_name": "Northgate Fire Protection Systems",
        "ship_to_address": "300 Northgate Dr, Portland, OR 97217",
        "price_tier": "standard",
        "aliases": ["Northgate Fire Protection", "Northgate FPS"],
    },
    {
        "account_id": "acct_005",
        "canonical_name": "Delta Water Works Ltd.",
        "ship_to_address": "22 Levee St, Baton Rouge, LA 70802",
        "price_tier": "preferred",
        "aliases": ["Delta Water Works", "Delta Waterworks"],
    },
    {
        "account_id": "acct_006",
        "canonical_name": "Union Square Facilities Group",
        "ship_to_address": "500 Market St, San Francisco, CA 94105",
        "price_tier": "standard",
        "aliases": ["Union Square Facilities", "USFG"],
    },
    {
        "account_id": "acct_007",
        "canonical_name": "Ironclad Refrigeration & Piping",
        "ship_to_address": "88 Foundry Ln, Cleveland, OH 44113",
        "price_tier": "premium",
        "aliases": ["Ironclad Refrigeration and Piping", "Ironclad R&P"],
    },
    {
        "account_id": "acct_008",
        "canonical_name": "Prairie States Mechanical Inc.",
        "ship_to_address": "615 Grain Elevator Rd, Omaha, NE 68102",
        "price_tier": "standard",
        "aliases": ["Prairie States Mechanical", "PSM Inc"],
    },
    {
        "account_id": "acct_009",
        "canonical_name": "Blue Harbor Marine Systems",
        "ship_to_address": "12 Pier Ave, Norfolk, VA 23510",
        "price_tier": "preferred",
        "aliases": ["Blue Harbor Marine", "Blue Harbor Marine Sys."],
    },
    {
        "account_id": "acct_010",
        "canonical_name": "Cascade HVAC & Plumbing",
        "ship_to_address": "940 Timberline Rd, Spokane, WA 99201",
        "price_tier": "standard",
        "aliases": ["Cascade HVAC and Plumbing", "Cascade H&P"],
    },
    {
        "account_id": "acct_011",
        "canonical_name": "Lonestar Process Piping LLC",
        "ship_to_address": "3300 Refinery Rd, Houston, TX 77015",
        "price_tier": "premium",
        "aliases": ["Lonestar Process Piping", "Lone Star Process Piping"],
    },
    {
        "account_id": "acct_012",
        "canonical_name": "Greenfield Agricultural Systems",
        "ship_to_address": "10 Silo Cir, Des Moines, IA 50309",
        "price_tier": "standard",
        "aliases": ["Greenfield Ag Systems", "Greenfield Agricultural"],
    },
]


def main():
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    out_path = FIXTURES_DIR / "accounts.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(ACCOUNTS, f, indent=2)
    print(f"Wrote {len(ACCOUNTS)} accounts to {out_path}")


if __name__ == "__main__":
    main()
