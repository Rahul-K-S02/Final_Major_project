"""
GeneRisk — VCF Filter (runs inside the request, nothing persisted)
=====================================================================
Reads an uploaded VCF, keeps only clinically relevant SNPs, and returns a
tiny anonymised list of rs-IDs + genotype dosage. The uploaded file is
deleted by main.py immediately after this runs — raw genotype letters
are never stored or forwarded, only rs-ID + dosage number. This preserves
the "privacy-by-design edge filtering" concept even though it now runs
inside the cloud backend rather than literally on the user's laptop.
"""
try:
    import vcf
except ImportError:
    vcf = None

import os
import json
import time
from .clinvar_lookup import ClinVarLookup
from .prs_engine import PRSEngine


class VCFEdgeFilter:
    def __init__(self):
        self.clinvar = ClinVarLookup()
        self._prs = PRSEngine()
        self.stats = {"total_variants": 0, "filtered_variants": 0}
        self._known_rs_ids: set | None = None

    def parse_and_filter(self, vcf_file_path: str) -> dict:
        start_time = time.time()
        self.stats = {"total_variants": 0, "filtered_variants": 0}
        print(f"\n[FILTER] Starting VCF filtering: {vcf_file_path}")

        if self._known_rs_ids is None:
            supported = sorted(self._prs.supported_rs_ids())
            self._known_rs_ids = self.clinvar.known_clinical_rs_ids(supported)
        known_rs_ids = self._known_rs_ids

        filtered_snps = self._filter_vcf(vcf_file_path, known_rs_ids)
        processing_time = round(time.time() - start_time, 2)
        reduction = round(
            (1 - self.stats["filtered_variants"] / max(self.stats["total_variants"], 1)) * 100, 1
        )

        result = {
            "filtered_snps": filtered_snps,
            "stats": {
                "total_variants": self.stats["total_variants"],
                "filtered_variants": self.stats["filtered_variants"],
                "reduction_percent": reduction,
                "data_sent_to_cloud_mb": round(len(json.dumps(filtered_snps)) / 1024 / 1024, 3),
            },
            "processing_time_sec": processing_time,
        }
        print(f"[FILTER] {self.stats['total_variants']:,} variants -> {self.stats['filtered_variants']:,} clinical SNPs "
              f"({reduction}% reduction) in {processing_time}s")
        return result

    def _filter_vcf(self, vcf_file_path: str, known_rs_ids: set) -> list:
        filtered = []
        try:
            if vcf is not None:
                with open(vcf_file_path, "r", encoding="utf-8", errors="ignore") as handle:
                    for record in vcf.Reader(handle):
                        self.stats["total_variants"] += 1
                        if not record.ID:
                            continue
                        rs_id = str(record.ID)
                        if rs_id not in known_rs_ids or len(record.REF) != 1:
                            continue
                        dosage = self._calculate_dosage(record)
                        if dosage is None:
                            continue
                        filtered.append({
                            "rs_id": rs_id, "chromosome": str(record.CHROM), "position": record.POS,
                            "genotype_dosage": dosage,
                        })
                        self.stats["filtered_variants"] += 1
            else:
                with open(vcf_file_path, "r", encoding="utf-8", errors="ignore") as handle:
                    for line in handle:
                        self.stats["total_variants"] += 1
                        if line.startswith("#") or not line.strip():
                            continue
                        cols = line.rstrip("\n").split("\t")
                        if len(cols) < 10:
                            continue
                        rs_id = cols[2].strip()
                        if not rs_id or not rs_id.startswith("rs") or rs_id not in known_rs_ids:
                            continue
                        if len(cols[3].strip()) != 1:
                            continue
                        dosage = self._calculate_dosage_from_columns(cols)
                        if dosage is None:
                            continue
                        filtered.append({
                            "rs_id": rs_id, "chromosome": cols[0].strip(),
                            "position": int(cols[1]) if cols[1].strip().isdigit() else None,
                            "genotype_dosage": dosage,
                        })
                        self.stats["filtered_variants"] += 1
        except Exception as e:
            print(f"[FILTER] VCF parse error: {e}")
        return filtered

    def _calculate_dosage_from_columns(self, columns: list) -> int | None:
        try:
            genotype = columns[9].split(":", 1)[0].strip()
            alleles = genotype.replace("|", "/").split("/")
            if len(alleles) != 2:
                return None
            return sum(1 for a in alleles if a not in ["0", ".", None])
        except Exception:
            return None

    def _calculate_dosage(self, record) -> int | None:
        try:
            if not record.samples:
                return None
            gt = record.samples[0].data.GT
            if gt is None:
                return None
            alleles = gt.replace("|", "/").split("/")
            if len(alleles) != 2:
                return None
            return sum(1 for a in alleles if a not in ["0", ".", None])
        except Exception:
            return None


def create_sample_vcf(output_path: str = "/tmp/sample_test.vcf"):
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    content = """##fileformat=VCFv4.1
#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tSAMPLE
10\t114758349\trs7903146\tC\tT\t.\tPASS\tgene=TCF7L2\tGT\t0/1
11\t17418149\trs5219\tC\tT\t.\tPASS\tgene=KCNJ11\tGT\t1/1
4\t6302519\trs10811661\tT\tC\t.\tPASS\tgene=CDKN2A\tGT\t0/1
19\t45411941\trs429358\tT\tC\t.\tPASS\tgene=APOE\tGT\t0/0
17\t41246481\trs80357906\tG\tA\t.\tPASS\tgene=BRCA1\tGT\t0/1
"""
    with open(output_path, "w") as f:
        f.write(content)
    return output_path
