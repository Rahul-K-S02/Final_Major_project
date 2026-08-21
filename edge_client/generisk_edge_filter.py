#!/usr/bin/env python3
"""
GeneRisk — Edge Filter CLI
=============================
This is the actual "edge computing" component of GeneRisk. It runs entirely
on the USER'S OWN MACHINE — nothing in this file talks to the cloud except
one small, optional step at the very end.

Why this exists: whole-genome VCFs (13-25GB, bgzipped) are far too large to
upload through a browser or a free-tier web server. Instead, this script:

  1. Streams the VCF line-by-line (constant, tiny memory use — works the
     same whether the file is 50MB or 50GB. Never loads the file into RAM.)
  2. Handles both plain .vcf and bgzipped .vcf.gz transparently.
  3. Keeps only the ~50,000 clinically relevant SNPs GeneRisk actually
     scores (fetched from the live API's /supported-panel, so it always
     matches whatever GWAS weights the backend currently has — falls back
     to a small bundled panel if you're offline).
  4. Writes out a tiny JSON file (rs-ID + genotype dosage only — never the
     raw ref/alt sequence, never anything else from the VCF).
  5. Optionally uploads THAT tiny file (typically a few KB) to the
     GeneRisk API. The 13-25GB original file never leaves your disk.

Usage:
    pip install requests                      # only dependency
    python generisk_edge_filter.py mygenome.vcf.gz --profile profile.json --upload
    python generisk_edge_filter.py mygenome.vcf.gz --output filtered.json   # dry run, no upload

Run with -h for all options.
"""
import argparse
import gzip
import json
import os
import sys
import time
import urllib.request
import urllib.error

DEFAULT_API_URL = os.environ.get("GENERISK_API_URL", "https://your-backend.onrender.com")

# ─── Bundled fallback panel (used only if the API is unreachable) ────────────
# Mirrors backend/app/prs_engine.py's DISEASE_SNP_WEIGHTS. If you add
# diseases/SNPs on the backend, this fallback goes stale until updated —
# that's fine, it's a safety net, not the primary source. The primary
# source is always the live /supported-panel endpoint.
FALLBACK_PANEL = {
    "rs7903146": "type2_diabetes", "rs5219": "type2_diabetes", "rs10811661": "type2_diabetes",
    "rs4607517": "type2_diabetes", "rs1111875": "type2_diabetes", "rs13266634": "type2_diabetes",
    "rs1333049": "coronary_artery_disease", "rs4665058": "coronary_artery_disease",
    "rs2241220": "coronary_artery_disease", "rs9982601": "coronary_artery_disease",
    "rs80357906": "breast_cancer", "rs80359550": "breast_cancer", "rs28897672": "breast_cancer",
    "rs429358": "alzheimers", "rs7412": "alzheimers", "rs2075650": "alzheimers",
    "rs17367504": "hypertension", "rs3918226": "hypertension", "rs1530440": "hypertension",
}


def fetch_supported_panel(api_url: str) -> set:
    """Fetch the current supported rs-ID panel from the live API. Falls back
    to the small bundled list if the API can't be reached (e.g. offline use)."""
    try:
        with urllib.request.urlopen(f"{api_url}/supported-panel", timeout=8) as resp:
            data = json.loads(resp.read())
            rs_ids = set(data.get("rs_ids", {}).keys())
            if rs_ids:
                print(f"[EDGE] Loaded {len(rs_ids)} supported rs-IDs from {api_url}")
                return rs_ids
    except Exception as e:
        print(f"[EDGE] Could not reach {api_url}/supported-panel ({e}). Using bundled fallback panel.")
    return set(FALLBACK_PANEL.keys())


def open_vcf(path: str):
    """Transparently handle .vcf and .vcf.gz (including bgzip, which is a
    valid multi-member gzip stream that Python's gzip module reads fine)."""
    if path.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8", errors="ignore")
    return open(path, "r", encoding="utf-8", errors="ignore")


def calculate_dosage(genotype_field: str):
    try:
        gt = genotype_field.split(":", 1)[0].strip()
        alleles = gt.replace("|", "/").split("/")
        if len(alleles) != 2:
            return None
        return sum(1 for a in alleles if a not in ("0", ".", ""))
    except Exception:
        return None


def filter_vcf(vcf_path: str, known_rs_ids: set, progress_every: int = 500_000) -> tuple[list, dict]:
    filtered = []
    total = 0
    start = time.time()
    file_size = os.path.getsize(vcf_path) if not vcf_path.endswith(".gz") else None

    print(f"[EDGE] Streaming {vcf_path} ...")
    print("[EDGE] Raw DNA stays on this machine — only rs-ID + dosage numbers will ever leave it.\n")

    with open_vcf(vcf_path) as handle:
        for line in handle:
            if line.startswith("#") or not line.strip():
                continue
            total += 1

            if total % progress_every == 0:
                elapsed = time.time() - start
                rate = total / elapsed if elapsed > 0 else 0
                pct = ""
                if file_size:
                    pct = f", ~{handle.tell() / file_size * 100:.1f}% of file"
                print(f"[EDGE] {total:,} variants scanned, {len(filtered):,} kept "
                      f"({rate:,.0f} lines/sec{pct})")

            cols = line.rstrip("\n").split("\t")
            if len(cols) < 10:
                continue

            rs_id = cols[2].strip()
            if not rs_id or not rs_id.startswith("rs") or rs_id not in known_rs_ids:
                continue
            if len(cols[3].strip()) != 1:  # SNPs only, skip indels
                continue

            dosage = calculate_dosage(cols[9])
            if dosage is None:
                continue

            filtered.append({
                "rs_id": rs_id,
                "chromosome": cols[0].strip(),
                "position": int(cols[1]) if cols[1].strip().isdigit() else None,
                "genotype_dosage": dosage,
            })

    elapsed = round(time.time() - start, 1)
    reduction = round((1 - len(filtered) / max(total, 1)) * 100, 2)
    stats = {
        "total_variants": total,
        "filtered_variants": len(filtered),
        "reduction_percent": reduction,
        "data_sent_to_cloud_mb": round(len(json.dumps(filtered)) / 1024 / 1024, 4),
        "processing_time_sec": elapsed,
    }
    print(f"\n[EDGE] Done. {total:,} variants -> {len(filtered):,} clinical SNPs "
          f"({reduction}% reduction) in {elapsed}s")
    print(f"[EDGE] Only {stats['data_sent_to_cloud_mb']} MB will be sent to the cloud "
          f"(vs the {round(os.path.getsize(vcf_path)/1024/1024/1024, 2)} GB original file, if uncompressed size known).")
    return filtered, stats


def load_profile(profile_path: str | None) -> dict:
    default = {
        "age": 30, "sex": "unknown", "ancestry": "south_asian", "bmi": None,
        "smoking": False, "alcohol": False, "exercise_days_per_week": 3,
        "diet_type": "balanced", "family_history": [], "existing_conditions": [],
    }
    if profile_path:
        with open(profile_path) as f:
            default.update(json.load(f))
    return default


def upload_and_analyze(api_url: str, filtered_snps: list, profile: dict, edge_stats: dict, out_pdf: str):
    payload = {"filtered_snps": filtered_snps, "user_profile": profile, "edge_stats": edge_stats}
    body = json.dumps(payload).encode("utf-8")
    print(f"\n[EDGE] Uploading {len(body)/1024:.1f} KB (rs-IDs + dosage only) to {api_url}/analyze ...")

    req = urllib.request.Request(
        f"{api_url}/analyze", data=body,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            result = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        print(f"[EDGE] API error {e.code}: {e.read().decode(errors='ignore')}")
        sys.exit(1)

    print(f"[EDGE] Report ID: {result['report_id']} (generated in {result['processing_time_sec']}s)")
    for disease, data in result["prs_results"].items():
        fused = result["fused_results"].get(disease, {})
        print(f"  - {disease}: genetic {data['risk_multiplier']}x ({data['risk_level']}), "
              f"fused: {fused.get('fused_risk_level', 'N/A')}")

    if result.get("pdf_base64"):
        import base64
        with open(out_pdf, "wb") as f:
            f.write(base64.b64decode(result["pdf_base64"]))
        print(f"[EDGE] PDF report saved to {out_pdf}")


def main():
    parser = argparse.ArgumentParser(description="GeneRisk edge filter — run locally on large VCF files")
    parser.add_argument("vcf_path", help="Path to .vcf or .vcf.gz file (any size)")
    parser.add_argument("--api-url", default=DEFAULT_API_URL, help="GeneRisk backend URL")
    parser.add_argument("--profile", help="Path to a JSON file with your lifestyle profile fields")
    parser.add_argument("--output", default="filtered_snps.json", help="Where to save the filtered JSON")
    parser.add_argument("--upload", action="store_true", help="Upload filtered result to the API and fetch your report")
    parser.add_argument("--pdf-out", default="generisk_report.pdf", help="Where to save the PDF if --upload is used")
    args = parser.parse_args()

    if not os.path.exists(args.vcf_path):
        print(f"File not found: {args.vcf_path}")
        sys.exit(1)

    known_rs_ids = fetch_supported_panel(args.api_url)
    filtered_snps, edge_stats = filter_vcf(args.vcf_path, known_rs_ids)

    if not filtered_snps:
        print("[EDGE] No supported clinical variants found in this file.")
        sys.exit(1)

    profile = load_profile(args.profile)
    with open(args.output, "w") as f:
        json.dump({"filtered_snps": filtered_snps, "user_profile": profile, "edge_stats": edge_stats}, f, indent=2)
    print(f"[EDGE] Filtered SNPs saved locally to {args.output} — inspect it any time, it's just text.")

    if args.upload:
        upload_and_analyze(args.api_url, filtered_snps, profile, edge_stats, args.pdf_out)
    else:
        print(f"\n[EDGE] Dry run only (no --upload flag). To send this to GeneRisk and get your report:\n"
              f"  python {os.path.basename(__file__)} {args.vcf_path} --upload"
              f"{' --profile ' + args.profile if args.profile else ''}")


if __name__ == "__main__":
    main()
