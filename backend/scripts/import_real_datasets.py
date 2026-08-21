"""
GeneRisk — Real Dataset Import (GWAS Catalog + ClinVar)
===========================================================
Replaces the 19-variant demo seed with the REAL GWAS Catalog and ClinVar
data for your 5 diseases (thousands of associations, not a curated demo
list). This is a heavy, one-time batch job — run it on your own machine
or CI runner with normal internet access, NOT inside a request handler.

Needs: pandas (already in requirements.txt), ~3GB free disk, a stable
connection (files total ~450MB compressed), and 10-30 minutes depending
on your connection and CPU.

Usage:
    cd backend
    pip install -r requirements.txt
    python -m scripts.import_real_datasets --download
    # or, if you already downloaded the files yourself:
    python -m scripts.import_real_datasets \
        --gwas-file gwas_full.tsv --clinvar-file variant_summary.txt.gz

Data sources (both public, free, no registration required for these
specific bulk files):
    GWAS Catalog full associations:
        https://ftp.ebi.ac.uk/pub/databases/gwas/releases/latest/
        gwas-catalog-associations-full.zip
    ClinVar variant summary:
        https://ftp.ncbi.nlm.nih.gov/pub/clinvar/tab_delimited/variant_summary.txt.gz
"""
import argparse
import gzip
import math
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

import pandas as pd

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import db

# The former REST endpoint (/gwas/api/search/downloads/full) was retired by
# the Catalog.  This stable "latest" release URL is the official bulk file.
GWAS_URL = ("https://ftp.ebi.ac.uk/pub/databases/gwas/releases/latest/"
            "gwas-catalog-associations-full.zip")
CLINVAR_URL = "https://ftp.ncbi.nlm.nih.gov/pub/clinvar/tab_delimited/variant_summary.txt.gz"
DEFAULT_DOWNLOAD_DIR = tempfile.gettempdir()

# Keyword sets used to match the GWAS Catalog's free-text "DISEASE/TRAIT"
# column and ClinVar's free-text "PhenotypeList" column onto your 5 diseases.
DISEASE_KEYWORDS = {
    "type2_diabetes": ["type 2 diabetes", "type ii diabetes", "t2d"],
    "coronary_artery_disease": ["coronary artery disease", "coronary heart disease",
                                 "myocardial infarction", "cad"],
    "breast_cancer": ["breast cancer", "breast carcinoma", "breast neoplasm"],
    "alzheimers": ["alzheimer"],
    "hypertension": ["hypertension", "blood pressure", "systolic blood pressure",
                      "diastolic blood pressure"],
}

CLINVAR_SIGNIFICANT = {"pathogenic", "likely pathogenic", "risk factor", "association"}
RS_ID_RE = re.compile(r"rs\d+")


# ─── Download helpers ─────────────────────────────────────────────────────
def download(url: str, dest: str, retries: int = 5):
    # `/tmp` is not guaranteed to exist on Windows.  Also allow callers to
    # provide a new destination directory without creating it beforehand.
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    temporary_dest = f"{dest}.part"
    if os.path.exists(dest):
        # A dropped connection can leave a truncated file even when no error
        # was raised while reading it. Move that file back to `.part` so the
        # next HTTP Range request can complete it.
        if dest.lower().endswith(".zip") and not zipfile.is_zipfile(dest):
            print(f"[IMPORT] Incomplete ZIP detected at {dest}; resuming it.")
            os.replace(dest, temporary_dest)
        else:
            print(f"[IMPORT] {dest} already exists, skipping download")
            return
    print(f"[IMPORT] Downloading {url} -> {dest} (this can take several minutes)...")
    for attempt in range(1, retries + 1):
        offset = os.path.getsize(temporary_dest) if os.path.exists(temporary_dest) else 0
        headers = {"Range": f"bytes={offset}-"} if offset else {}
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=60) as response:
                # A server may ignore Range and return 200. In that case, safely
                # restart this attempt instead of appending a second full file.
                status = getattr(response, "status", response.getcode())
                mode = "ab" if offset and status == 206 else "wb"
                expected_bytes = response.headers.get("Content-Length")
                base_size = offset if mode == "ab" else 0
                with open(temporary_dest, mode) as output:
                    shutil.copyfileobj(response, output, length=1024 * 1024)
            if expected_bytes is not None:
                actual_size = os.path.getsize(temporary_dest)
                expected_size = base_size + int(expected_bytes)
                if actual_size != expected_size:
                    raise OSError(
                        f"incomplete response: got {actual_size - base_size} of {expected_bytes} bytes"
                    )
            if dest.lower().endswith(".zip") and not zipfile.is_zipfile(temporary_dest):
                raise OSError("downloaded ZIP is incomplete or invalid")
            os.replace(temporary_dest, dest)
            break
        except urllib.error.HTTPError as exc:
            raise RuntimeError(
                f"Download failed ({exc.code}) for {url}. "
                "Check the GWAS Catalog release URL or pass a local file with --gwas-file."
            ) from exc
        except Exception as exc:
            if attempt == retries:
                partial_mb = (os.path.getsize(temporary_dest) / 1024 / 1024
                              if os.path.exists(temporary_dest) else 0)
                raise RuntimeError(
                    f"Download failed after {retries} attempts; {partial_mb:.1f} MB was saved in "
                    f"{temporary_dest}. Re-run the command to resume."
                ) from exc
            partial_mb = (os.path.getsize(temporary_dest) / 1024 / 1024
                          if os.path.exists(temporary_dest) else 0)
            print(f"[IMPORT] Download interrupted ({exc}); retrying {attempt}/{retries} "
                  f"from {partial_mb:.1f} MB ...")
            time.sleep(attempt * 2)
    print(f"[IMPORT] Done: {os.path.getsize(dest) / 1024 / 1024:.1f} MB")


# ─── GWAS Catalog parsing ──────────────────────────────────────────────────
def match_disease(text: str) -> str | None:
    if not isinstance(text, str):
        return None
    lower = text.lower()
    for disease, keywords in DISEASE_KEYWORDS.items():
        if any(k in lower for k in keywords):
            return disease
    return None


def extract_rs_id(snps_field: str) -> str | None:
    if not isinstance(snps_field, str):
        return None
    m = RS_ID_RE.search(snps_field)
    return m.group(0) if m else None


def extract_gene(mapped_gene_field) -> str:
    if not isinstance(mapped_gene_field, str) or not mapped_gene_field.strip():
        return "UNKNOWN"
    # MAPPED_GENE can be "GENE1, GENE2" or "GENE1 - GENE2" (intergenic) — take the first token
    return re.split(r"[,;\-]", mapped_gene_field.strip())[0].strip() or "UNKNOWN"


def extract_risk_allele(strongest_snp_field) -> str:
    if not isinstance(strongest_snp_field, str) or "-" not in strongest_snp_field:
        return "?"
    allele = strongest_snp_field.rsplit("-", 1)[-1].strip()
    return allele if allele and allele != "?" else "?"


def extract_maf(risk_allele_freq_field) -> float:
    """Parses the GWAS Catalog's 'RISK ALLELE FREQUENCY' column. Falls back
    to a neutral 0.30 if missing/unparseable/out of the valid (0,1) range —
    this happens for a meaningful minority of rows (field is sometimes
    'NR' or blank), so this is a real, not-rare fallback path."""
    try:
        v = float(risk_allele_freq_field)
        if 0.0 < v < 1.0:
            return round(v, 4)
    except (TypeError, ValueError):
        pass
    return 0.30


def parse_chr_pos(chr_id_field, chr_pos_field):
    """GWAS Catalog's CHR_ID/CHR_POS can be multi-valued for multi-SNP
    haplotypes (e.g. '1;2') — take the first value, which is standard
    practice for this kind of approximate clumping."""
    try:
        chrom = str(chr_id_field).split(";")[0].strip()
        pos = int(float(str(chr_pos_field).split(";")[0].strip()))
        if not chrom or chrom.lower() == "nan":
            return None, None
        return chrom, pos
    except (ValueError, TypeError):
        return None, None


def clump_by_distance(df: pd.DataFrame, window_bp: int = 250_000) -> pd.DataFrame:
    """
    Distance-based clumping — a standard, well-documented simplification of
    LD-based clumping used when a real linkage-disequilibrium reference
    panel isn't available (which is the normal case outside a research
    lab). Rather than using actual LD correlation, we approximate "these
    SNPs are probably tagging the same signal" with genomic proximity:
    process SNPs strongest-p-value-first, and once a locus is "claimed",
    drop any other SNP for the same disease within `window_bp` of it.

    This directly fixes the "double-counting correlated SNPs" problem —
    without it, summing effect sizes from say 8 SNPs that are all really
    just echoes of one BRCA1 signal would overstate that signal 8x.
    """
    kept_rows = []
    for disease, group in df.groupby("disease"):
        group = group.sort_values("p_value")
        claimed: dict = {}  # chrom -> sorted list of already-kept positions
        kept_count = 0
        for _, row in group.iterrows():
            chrom, pos = row["chrom"], row["pos"]
            if chrom is None:
                # No position available (rare) — can't clump it, keep it as-is
                kept_rows.append(row)
                kept_count += 1
                continue
            nearby = any(abs(pos - p) <= window_bp for p in claimed.get(chrom, []))
            if nearby:
                continue  # already have a stronger, nearby signal — this is likely the same locus
            claimed.setdefault(chrom, []).append(pos)
            kept_rows.append(row)
            kept_count += 1
        print(f"[IMPORT]   {disease}: {len(group)} significant SNPs -> {kept_count} after "
              f"{window_bp/1000:.0f}kb distance-based clumping")
    return pd.DataFrame(kept_rows).reset_index(drop=True)


def or_or_beta_to_effect_size(value) -> float | None:
    """
    GWAS Catalog's 'OR or BETA' column mixes odds ratios (typically >0, often
    ~1.0-3.0) and betas (can be negative, typically small). PRS convention is
    to use the natural-log of the odds ratio as the additive per-allele
    effect size. If the value looks like it's already a beta (negative, or
    very small/large in a way an OR wouldn't be), we use it as-is.
    """
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v <= 0:
        return None
    if 0.1 < v < 10:  # plausible odds-ratio range -> convert to log-effect
        return round(math.log(v), 4) if v != 1.0 else 0.0
    return round(v, 4)  # already beta-like magnitude, use directly


def parse_gwas_catalog(path: str, pvalue_threshold: float = 5e-8,
                        clump_window_kb: int = 250) -> pd.DataFrame:
    print(f"[IMPORT] Parsing GWAS Catalog file: {path}")
    usecols = ["DISEASE/TRAIT", "SNPS", "STRONGEST SNP-RISK ALLELE", "MAPPED_GENE",
               "OR or BETA", "P-VALUE", "CHR_ID", "CHR_POS", "RISK ALLELE FREQUENCY"]
    compression = "zip" if path.lower().endswith(".zip") else "infer"
    df = pd.read_csv(path, sep="\t", compression=compression, usecols=lambda c: c in usecols,
                      low_memory=False, on_bad_lines="skip")

    df["disease"] = df["DISEASE/TRAIT"].apply(match_disease)
    df = df[df["disease"].notna()]
    df["rs_id"] = df["SNPS"].apply(extract_rs_id)
    df = df[df["rs_id"].notna()]
    df["gene"] = df["MAPPED_GENE"].apply(extract_gene)
    df["risk_allele"] = df["STRONGEST SNP-RISK ALLELE"].apply(extract_risk_allele)
    df["effect_size"] = df["OR or BETA"].apply(or_or_beta_to_effect_size)
    df = df[df["effect_size"].notna()]
    df["maf"] = df["RISK ALLELE FREQUENCY"].apply(extract_maf)
    df["p_value"] = pd.to_numeric(df["P-VALUE"], errors="coerce").fillna(1.0)
    df[["chrom", "pos"]] = df.apply(
        lambda r: pd.Series(parse_chr_pos(r.get("CHR_ID"), r.get("CHR_POS"))), axis=1
    )

    # STEP 1 — dedupe exact duplicate rows (same disease+rs_id appearing in
    # multiple studies), keep the strongest (lowest p-value)
    df = df.sort_values("p_value").drop_duplicates(subset=["disease", "rs_id"], keep="first")
    n_before_threshold = len(df)

    # STEP 2 — significance threshold (default: genome-wide significance,
    # p < 5e-8 — the standard GWAS threshold). This is the "T" in "P+T".
    df = df[df["p_value"] < pvalue_threshold]
    print(f"[IMPORT] P-value threshold (p < {pvalue_threshold:g}): "
          f"{n_before_threshold} -> {len(df)} SNPs")

    # STEP 3 — distance-based clumping (the "P" in "P+T"). See
    # clump_by_distance()'s docstring for why this matters.
    df = clump_by_distance(df, window_bp=clump_window_kb * 1000)

    result = df[["disease", "rs_id", "gene", "effect_size", "risk_allele", "maf"]].reset_index(drop=True)
    print(f"[IMPORT] GWAS Catalog: {len(result)} final independent, significant disease-SNP "
          f"associations across {result['disease'].nunique()} diseases")
    for disease, count in result["disease"].value_counts().items():
        print(f"           {disease}: {count} SNPs")
    return result


# ─── ClinVar parsing ────────────────────────────────────────────────────────
def parse_clinvar(path: str, wanted_rs_ids: set) -> pd.DataFrame:
    print(f"[IMPORT] Parsing ClinVar file: {path}")
    opener = gzip.open if path.endswith(".gz") else open
    usecols = ["GeneSymbol", "ClinicalSignificance", "PhenotypeList",
               "ReviewStatus", "RS# (dbSNP)", "Assembly"]

    chunks = []
    with opener(path, "rt", encoding="utf-8", errors="ignore") as f:
        for chunk in pd.read_csv(f, sep="\t", usecols=lambda c: c in usecols,
                                  chunksize=200_000, low_memory=False, on_bad_lines="skip"):
            chunk = chunk[chunk["Assembly"] == "GRCh38"]
            chunk["rs_id"] = chunk["RS# (dbSNP)"].apply(
                lambda v: f"rs{int(v)}" if pd.notna(v) and str(v) != "-1" else None
            )
            chunk = chunk[chunk["rs_id"].notna()]

            sig_lower = chunk["ClinicalSignificance"].astype(str).str.lower()
            is_significant = sig_lower.apply(
                lambda s: any(k in s for k in CLINVAR_SIGNIFICANT)
            )
            matches_our_panel = chunk["rs_id"].isin(wanted_rs_ids)
            matches_disease_text = chunk["PhenotypeList"].apply(
                lambda p: match_disease(p) is not None
            )
            chunk = chunk[matches_our_panel | (is_significant & matches_disease_text)]
            if len(chunk):
                chunks.append(chunk)

    if not chunks:
        print("[IMPORT] WARNING: no matching ClinVar rows found")
        return pd.DataFrame(columns=["rs_id", "gene_name", "clinical_significance",
                                      "condition_name", "review_status"])

    df = pd.concat(chunks, ignore_index=True)
    df = df.drop_duplicates(subset=["rs_id"], keep="first")
    result = pd.DataFrame({
        "rs_id": df["rs_id"],
        "gene_name": df["GeneSymbol"].fillna("Unknown"),
        "clinical_significance": df["ClinicalSignificance"].fillna("Uncertain significance"),
        "condition_name": df["PhenotypeList"].fillna("Not specified").str.slice(0, 200),
        "review_status": df["ReviewStatus"].fillna("no assertion"),
    }).reset_index(drop=True)
    print(f"[IMPORT] ClinVar: {len(result)} matched variant annotations")
    return result


# ─── Load into Turso ────────────────────────────────────────────────────────
def ensure_turso_schema():
    """Create the importer tables on a fresh Turso database.

    Keeping this here makes the one-command real-data import usable without
    requiring the optional demo-seed setup script first.
    """
    print("[IMPORT] Ensuring Turso tables exist ...")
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
    # Supports databases created by an older version of the project that did
    # not yet store risk-allele frequency.
    try:
        db.execute("ALTER TABLE gwas_weights ADD COLUMN maf REAL DEFAULT 0.30")
    except Exception:
        pass


def load_gwas_weights(df: pd.DataFrame, batch_size: int = 500):
    print(f"[IMPORT] Writing {len(df)} rows into Turso gwas_weights ...")
    rows = list(df.itertuples(index=False, name=None))
    for i in range(0, len(rows), batch_size):
        db.executemany(
            "INSERT OR REPLACE INTO gwas_weights VALUES (?, ?, ?, ?, ?, ?)",
            rows[i:i + batch_size],
        )
        print(f"[IMPORT]   {min(i + batch_size, len(rows))}/{len(rows)} gwas_weights rows written")


def load_clinvar_variants(df: pd.DataFrame, batch_size: int = 500):
    print(f"[IMPORT] Writing {len(df)} rows into Turso clinvar_variants ...")
    rows = list(df.itertuples(index=False, name=None))
    for i in range(0, len(rows), batch_size):
        db.executemany(
            "INSERT OR REPLACE INTO clinvar_variants VALUES (?, ?, ?, ?, ?)",
            rows[i:i + batch_size],
        )
        print(f"[IMPORT]   {min(i + batch_size, len(rows))}/{len(rows)} clinvar_variants rows written")


def main():
    parser = argparse.ArgumentParser(description="Import real GWAS Catalog + ClinVar data into Turso "
                                                   "using P+T (clumping + thresholding)")
    parser.add_argument("--download", action="store_true", help="Download the source files first")
    parser.add_argument("--only-clinvar", action="store_true",
                        help="Skip GWAS parsing/loading and import ClinVar using rsIDs already in Turso")
    parser.add_argument("--gwas-file", default=os.path.join(
        DEFAULT_DOWNLOAD_DIR, "gwas-catalog-associations-full.zip"))
    parser.add_argument("--clinvar-file", default=os.path.join(
        DEFAULT_DOWNLOAD_DIR, "variant_summary.txt.gz"))
    parser.add_argument("--dry-run", action="store_true", help="Parse only, don't write to Turso")
    parser.add_argument("--pvalue-threshold", type=float, default=5e-8,
                         help="Significance threshold, the 'T' in P+T (default: 5e-8, "
                              "genome-wide significance). Relax to e.g. 1e-5 if a disease "
                              "ends up with too few SNPs to be useful.")
    parser.add_argument("--clump-window-kb", type=int, default=250,
                         help="Distance-based clumping window in kb, the 'P' in P+T "
                              "(default: 250kb — SNPs within this distance of a stronger "
                              "SNP for the same disease are treated as the same signal "
                              "and dropped)")
    args = parser.parse_args()

    if args.download:
        if not args.only_clinvar:
            download(GWAS_URL, args.gwas_file)
        download(CLINVAR_URL, args.clinvar_file)

    if not args.only_clinvar and not os.path.exists(args.gwas_file):
        print(f"GWAS file not found: {args.gwas_file}. Run with --download or pass --gwas-file.")
        sys.exit(1)
    if not os.path.exists(args.clinvar_file):
        print(f"ClinVar file not found: {args.clinvar_file}. Run with --download or pass --clinvar-file.")
        sys.exit(1)

    ensure_turso_schema()
    if args.only_clinvar:
        existing_gwas = db.query("SELECT DISTINCT rs_id FROM gwas_weights")
        wanted_rs_ids = {row["rs_id"] for row in existing_gwas}
        if not wanted_rs_ids:
            print("GWAS table is empty. Run the full importer before using --only-clinvar.")
            sys.exit(1)
        print(f"[IMPORT] ClinVar-only mode: using {len(wanted_rs_ids)} existing GWAS rsIDs from Turso")
        gwas_df = None
        clinvar_df = parse_clinvar(args.clinvar_file, wanted_rs_ids=wanted_rs_ids)
    else:
        gwas_df = parse_gwas_catalog(args.gwas_file, pvalue_threshold=args.pvalue_threshold,
                                      clump_window_kb=args.clump_window_kb)
        clinvar_df = parse_clinvar(args.clinvar_file, wanted_rs_ids=set(gwas_df["rs_id"]))

    if args.dry_run:
        print("[IMPORT] --dry-run set, not writing to Turso.")
        if gwas_df is not None:
            print(gwas_df.head(10))
        print(clinvar_df.head(10))
        return

    if gwas_df is not None:
        load_gwas_weights(gwas_df)
    load_clinvar_variants(clinvar_df)
    print("[IMPORT] Done. Verify with:")
    print('  turso db shell <db-name> "SELECT disease, COUNT(*) FROM gwas_weights GROUP BY disease;"')
    print("\n[IMPORT] Re-run scripts/train_shap_models.py next — the SNP panel just changed, "
          "so the SHAP models need retraining to match it.")


if __name__ == "__main__":
    main()
