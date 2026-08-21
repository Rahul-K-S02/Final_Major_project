"""
GeneRisk — ClinVar Cloud Lookup (Turso)
========================================
Same interface as the original local-SQLite version, but the
`clinvar_variants` table now lives in Turso and is queried over HTTPS.
Falls back to a small built-in table if Turso isn't configured or the
network call fails, so the app never hard-crashes in a demo.
"""
from . import db

FALLBACK_ANNOTATIONS = {
    "rs7903146":  {"gene": "TCF7L2",  "significance": "risk factor",      "condition": "Type 2 Diabetes",          "review": "reviewed by expert panel"},
    "rs5219":     {"gene": "KCNJ11",  "significance": "risk factor",      "condition": "Type 2 Diabetes",          "review": "criteria provided"},
    "rs10811661": {"gene": "CDKN2A",  "significance": "risk factor",      "condition": "Type 2 Diabetes",          "review": "criteria provided"},
    "rs4607517":  {"gene": "GCK",     "significance": "risk factor",      "condition": "Type 2 Diabetes",          "review": "criteria provided"},
    "rs1333049":  {"gene": "CDKN2B",  "significance": "risk factor",      "condition": "Coronary artery disease",  "review": "criteria provided"},
    "rs80357906": {"gene": "BRCA1",   "significance": "Pathogenic",       "condition": "Hereditary breast cancer", "review": "reviewed by expert panel"},
    "rs80359550": {"gene": "BRCA2",   "significance": "Pathogenic",       "condition": "Hereditary breast cancer", "review": "reviewed by expert panel"},
    "rs429358":   {"gene": "APOE",    "significance": "risk factor",      "condition": "Alzheimer disease",        "review": "reviewed by expert panel"},
    "rs17367504": {"gene": "MTHFR",   "significance": "risk factor",      "condition": "Hypertension",             "review": "criteria provided"},
}


class ClinVarLookup:
    """Query cloud-hosted ClinVar (Turso) for SNP clinical significance."""

    def __init__(self):
        self.available = db.turso_configured()
        if not self.available:
            print("[ClinVar] TURSO_DATABASE_URL not set — using built-in fallback annotations.")

    def lookup(self, rs_id: str) -> dict:
        if self.available:
            try:
                rows = db.query(
                    "SELECT gene_name, clinical_significance, condition_name, review_status "
                    "FROM clinvar_variants WHERE rs_id = ? LIMIT 1",
                    (rs_id,),
                )
                if rows:
                    r = rows[0]
                    return {
                        "gene": r["gene_name"], "significance": r["clinical_significance"],
                        "condition": r["condition_name"], "review": r["review_status"],
                    }
            except Exception as e:
                print(f"[ClinVar] Turso query error for {rs_id}: {e}")
        return FALLBACK_ANNOTATIONS.get(rs_id, {
            "gene": "Unknown", "significance": "Uncertain significance",
            "condition": "Not specified", "review": "no assertion",
        })

    def lookup_batch(self, rs_ids: list) -> dict:
        results = {}
        if self.available and rs_ids:
            try:
                placeholders = ",".join("?" * len(rs_ids))
                rows = db.query(
                    f"SELECT rs_id, gene_name, clinical_significance, condition_name, review_status "
                    f"FROM clinvar_variants WHERE rs_id IN ({placeholders})",
                    tuple(rs_ids),
                )
                for r in rows:
                    results[r["rs_id"]] = {
                        "gene": r["gene_name"], "significance": r["clinical_significance"],
                        "condition": r["condition_name"], "review": r["review_status"],
                    }
                for rs_id in rs_ids:
                    if rs_id not in results:
                        results[rs_id] = FALLBACK_ANNOTATIONS.get(rs_id, {
                            "gene": "Unknown", "significance": "Uncertain significance",
                            "condition": "Not specified", "review": "no assertion",
                        })
                return results
            except Exception as e:
                print(f"[ClinVar] Turso batch query error: {e}")

        for rs_id in rs_ids:
            results[rs_id] = FALLBACK_ANNOTATIONS.get(rs_id, {
                "gene": "Unknown", "significance": "Uncertain significance",
                "condition": "Not specified", "review": "no assertion",
            })
        return results

    def known_clinical_rs_ids(self, supported_ids: list) -> set:
        """
        Return the subset of `supported_ids` that Turso confirms as
        Pathogenic / Likely pathogenic / risk factor, PLUS the full
        supported panel (many GWAS risk loci aren't flagged 'Pathogenic'
        in ClinVar but are still valid PRS inputs).
        """
        rs_ids = set(supported_ids)
        if self.available and supported_ids:
            try:
                placeholders = ",".join("?" * len(supported_ids))
                rows = db.query(
                    f"SELECT DISTINCT rs_id FROM clinvar_variants "
                    f"WHERE clinical_significance IN ('Pathogenic','Likely pathogenic','risk factor') "
                    f"AND rs_id IN ({placeholders})",
                    tuple(supported_ids),
                )
                rs_ids.update(r["rs_id"] for r in rows)
                print(f"[ClinVar] Confirmed {len(rows)} clinically-flagged rs-IDs from Turso")
            except Exception as e:
                print(f"[ClinVar] Turso panel query error: {e}. Using full supported panel.")
        return rs_ids


if __name__ == "__main__":
    cl = ClinVarLookup()
    for rs_id, info in cl.lookup_batch(["rs7903146", "rs429358", "rs80357906"]).items():
        print(f"{rs_id}: {info['gene']} — {info['significance']} — {info['condition']}")
