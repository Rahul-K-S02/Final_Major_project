"""
GeneRisk — Bulk GWAS Catalog Loader
======================================
Optional: once the demo seed (setup_turso_db.py) isn't enough, download
the real GWAS Catalog associations file:

    curl -O https://ftp.ebi.ac.uk/pub/databases/gwas/releases/latest/gwas-catalog-associations-full.zip

...filter/clean it into a CSV with columns:
    disease,rs_id,gene,effect_size,risk_allele

then run:
    python -m scripts.load_gwas_csv path/to/cleaned_gwas.csv
"""
import os
import sys
import csv

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import db


def main(csv_path: str):
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = [
            (r["disease"], r["rs_id"], r["gene"], float(r["effect_size"]), r["risk_allele"])
            for r in reader if r.get("rs_id", "").startswith("rs")
        ]
    print(f"[LOADER] Loading {len(rows)} rows into Turso gwas_weights...")
    for row in rows:
        db.execute("INSERT OR REPLACE INTO gwas_weights VALUES (?, ?, ?, ?, ?)", row)
    print("[LOADER] Done.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python -m scripts.load_gwas_csv <path_to_csv>")
        sys.exit(1)
    main(sys.argv[1])
