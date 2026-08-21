"""
GeneRisk — Turso Setup Script
================================
Run once after creating a free Turso database:

    pip install turso-cli   # or: curl -sSfL https://get.tur.so/install.sh | bash
    turso auth signup
    turso db create generisk-clinvar
    turso db show generisk-clinvar --url          # -> TURSO_DATABASE_URL
    turso db tokens create generisk-clinvar        # -> TURSO_AUTH_TOKEN
    # put both in backend/.env, then:
    python -m scripts.setup_turso_db

Creates two tables:
  clinvar_variants(rs_id, gene_name, clinical_significance, condition_name, review_status)
  gwas_weights(disease, rs_id, gene, effect_size, risk_allele, maf)

`maf` (risk allele frequency) powers the percentile-based risk scoring in
prs_engine.py — see that file's docstring for the statistics. Re-running
this script against an existing database (e.g. one created before this
column existed) automatically migrates it via ALTER TABLE.

Seeds them with a starter dataset covering the 5 diseases in the demo.
For the REAL GWAS Catalog + ClinVar data (thousands of variants, with real
allele frequencies and clumping/thresholding applied), use
scripts/import_real_datasets.py instead — this script is just a fast
sanity-check seed.
"""
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import db

CLINVAR_SEED = [
    ("rs7903146",  "TCF7L2",  "risk factor", "Type 2 Diabetes",         "reviewed by expert panel"),
    ("rs5219",     "KCNJ11",  "risk factor", "Type 2 Diabetes",         "criteria provided"),
    ("rs10811661", "CDKN2A",  "risk factor", "Type 2 Diabetes",         "criteria provided"),
    ("rs4607517",  "GCK",     "risk factor", "Type 2 Diabetes",         "criteria provided"),
    ("rs1111875",  "HHEX",    "risk factor", "Type 2 Diabetes",         "criteria provided"),
    ("rs13266634", "SLC30A8", "risk factor", "Type 2 Diabetes",         "criteria provided"),
    ("rs1333049",  "CDKN2B",  "risk factor", "Coronary artery disease", "criteria provided"),
    ("rs4665058",  "ABO",     "risk factor", "Coronary artery disease", "criteria provided"),
    ("rs2241220",  "MTHFR",   "risk factor", "Coronary artery disease", "criteria provided"),
    ("rs9982601",  "SLC5A3",  "risk factor", "Coronary artery disease", "criteria provided"),
    ("rs80357906", "BRCA1",   "Pathogenic",  "Hereditary breast cancer","reviewed by expert panel"),
    ("rs80359550", "BRCA2",   "Pathogenic",  "Hereditary breast cancer","reviewed by expert panel"),
    ("rs28897672", "BRCA1",   "risk factor", "Hereditary breast cancer","criteria provided"),
    ("rs429358",   "APOE",    "risk factor", "Alzheimer disease",       "reviewed by expert panel"),
    ("rs7412",     "APOE",    "risk factor", "Alzheimer disease",       "criteria provided"),
    ("rs2075650",  "TOMM40",  "risk factor", "Alzheimer disease",       "criteria provided"),
    ("rs17367504", "MTHFR",   "risk factor", "Hypertension",            "criteria provided"),
    ("rs3918226",  "NOS3",    "risk factor", "Hypertension",            "criteria provided"),
    ("rs1530440",  "UMOD",    "risk factor", "Hypertension",            "criteria provided"),
]

# (disease, rs_id, gene, effect_size, risk_allele, maf)
# maf values here are approximate/illustrative for this small demo panel —
# scripts/import_real_datasets.py pulls REAL allele frequencies from the
# GWAS Catalog's own "RISK ALLELE FREQUENCY" column when you load real data.
GWAS_SEED = [
    ("type2_diabetes", "rs7903146", "TCF7L2", 0.339, "T", 0.30),
    ("type2_diabetes", "rs5219", "KCNJ11", 0.220, "T", 0.36),
    ("type2_diabetes", "rs10811661", "CDKN2A", 0.274, "C", 0.17),
    ("type2_diabetes", "rs4607517", "GCK", 0.143, "A", 0.20),
    ("type2_diabetes", "rs1111875", "HHEX", 0.176, "C", 0.30),
    ("type2_diabetes", "rs13266634", "SLC30A8", 0.184, "C", 0.30),
    ("coronary_artery_disease", "rs1333049", "CDKN2B", 0.291, "C", 0.47),
    ("coronary_artery_disease", "rs4665058", "ABO", 0.180, "A", 0.20),
    ("coronary_artery_disease", "rs2241220", "MTHFR", 0.220, "T", 0.30),
    ("coronary_artery_disease", "rs9982601", "SLC5A3", 0.159, "T", 0.15),
    ("breast_cancer", "rs80357906", "BRCA1", 0.850, "A", 0.001),
    ("breast_cancer", "rs80359550", "BRCA2", 0.780, "C", 0.001),
    ("breast_cancer", "rs28897672", "BRCA1", 0.320, "T", 0.02),
    ("alzheimers", "rs429358", "APOE", 0.680, "C", 0.15),
    ("alzheimers", "rs7412", "APOE", 0.420, "T", 0.08),
    ("alzheimers", "rs2075650", "TOMM40", 0.310, "G", 0.16),
    ("hypertension", "rs17367504", "MTHFR", 0.198, "A", 0.30),
    ("hypertension", "rs3918226", "NOS3", 0.220, "T", 0.20),
    ("hypertension", "rs1530440", "UMOD", 0.157, "C", 0.18),
]


def main():
    print("[SETUP] Creating tables in Turso...")
    db.execute("""
        CREATE TABLE IF NOT EXISTS clinvar_variants (
            rs_id TEXT PRIMARY KEY,
            gene_name TEXT,
            clinical_significance TEXT,
            condition_name TEXT,
            review_status TEXT
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS gwas_weights (
            disease TEXT,
            rs_id TEXT,
            gene TEXT,
            effect_size REAL,
            risk_allele TEXT,
            maf REAL DEFAULT 0.30,
            PRIMARY KEY (disease, rs_id)
        )
    """)
    # Migration for databases created before the maf column existed —
    # harmless no-op (caught and ignored) if the column is already there.
    try:
        db.execute("ALTER TABLE gwas_weights ADD COLUMN maf REAL DEFAULT 0.30")
        print("[SETUP] Migrated existing gwas_weights table: added maf column")
    except Exception:
        pass  # column already exists — expected on a fresh table or re-run

    print(f"[SETUP] Seeding {len(CLINVAR_SEED)} ClinVar rows...")
    for row in CLINVAR_SEED:
        db.execute(
            "INSERT OR REPLACE INTO clinvar_variants VALUES (?, ?, ?, ?, ?)", row
        )

    print(f"[SETUP] Seeding {len(GWAS_SEED)} GWAS weight rows...")
    for row in GWAS_SEED:
        db.execute(
            "INSERT OR REPLACE INTO gwas_weights VALUES (?, ?, ?, ?, ?, ?)", row
        )

    print("[SETUP] Done. Verify with: turso db shell <db-name> \"SELECT COUNT(*) FROM gwas_weights\"")


if __name__ == "__main__":
    main()
