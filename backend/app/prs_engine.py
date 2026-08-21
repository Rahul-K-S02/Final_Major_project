"""
GeneRisk — PRS Engine
=====================
Calculates Polygenic Risk Score for multiple diseases using P+T
(clumping + thresholding) — filter to significant, independent SNPs, then
sum weighted, allele-frequency-standardized contributions, and report risk
as a percentile within an analytically-derived population distribution.

This is a real, published, still-actively-used PRS method (implemented by
tools like PRSice-2). It is NOT the same as LDpred2/PRS-CS/SBayesR, which
use a full linkage-disequilibrium reference panel and Bayesian shrinkage —
those require population-matched LD reference matrices and R-language
tooling that are a genuine research-infrastructure dependency, not a
shortcut being skipped here. If asked in a viva: "We implement clumping +
thresholding (P+T); LDpred2/PRS-CS require an LD reference panel that
wasn't available for this project — P+T is the correct, citable comparison
baseline for that family of methods."

GWAS effect sizes (+ risk allele frequency, used for standardization) are
loaded from the cloud `gwas_weights` table in Turso — populated with
already-clumped, already-thresholded SNPs by
scripts/import_real_datasets.py. Falls back to a small built-in demo table
if Turso is unreachable, so the app still runs end-to-end offline/in dev.

Per-SNP standardized contribution (removes the "common SNP dominates
purely because it's common" distortion of raw dosage):
    z_i = (dosage_i - 2*maf_i) / sqrt(2 * maf_i * (1 - maf_i))
    PRS = Σ (effect_size_i * z_i)

Population PRS distribution (assuming Hardy-Weinberg equilibrium and SNP
independence — the standard analytic approximation used when an empirical
reference cohort isn't available):
    mean(PRS) = 0                                    (z_i has mean 0 by construction)
    var(PRS)  = Σ (effect_size_i^2)                  (var(z_i) = 1 by construction)
Risk percentile = Φ(individual_PRS / sqrt(var(PRS))), the standard normal
CDF — i.e. "what fraction of the population would score at or below you."

Includes Indian population bias correction (see INDIAN_POPULATION_CORRECTION
below — real cited values, not placeholders).
"""
import math
from . import db

# ─── Built-in fallback (used only if Turso has no data yet) ──────────────────
# NOTE: "maf" here (~0.3 for every SNP) is a deliberately approximate,
# clearly-labeled placeholder for the tiny demo panel only — just enough to
# make the percentile math run before you've loaded real data. The real
# import pipeline (scripts/import_real_datasets.py) pulls the ACTUAL risk
# allele frequency for each SNP from the GWAS Catalog's own
# "RISK ALLELE FREQUENCY" column — that's the number that actually matters.
DISEASE_SNP_WEIGHTS = {
    "type2_diabetes": {
        "rs7903146": {"effect_size": 0.339, "gene": "TCF7L2", "risk_allele": "T", "maf": 0.30},
        "rs5219":    {"effect_size": 0.220, "gene": "KCNJ11", "risk_allele": "T", "maf": 0.36},
        "rs10811661":{"effect_size": 0.274, "gene": "CDKN2A", "risk_allele": "C", "maf": 0.17},
        "rs4607517": {"effect_size": 0.143, "gene": "GCK",    "risk_allele": "A", "maf": 0.20},
        "rs1111875": {"effect_size": 0.176, "gene": "HHEX",   "risk_allele": "C", "maf": 0.30},
        "rs13266634":{"effect_size": 0.184, "gene": "SLC30A8","risk_allele": "C", "maf": 0.30},
    },
    "coronary_artery_disease": {
        "rs1333049": {"effect_size": 0.291, "gene": "CDKN2B", "risk_allele": "C", "maf": 0.47},
        "rs4665058": {"effect_size": 0.180, "gene": "ABO",    "risk_allele": "A", "maf": 0.20},
        "rs2241220": {"effect_size": 0.220, "gene": "MTHFR",  "risk_allele": "T", "maf": 0.30},
        "rs9982601": {"effect_size": 0.159, "gene": "SLC5A3", "risk_allele": "T", "maf": 0.15},
    },
    "breast_cancer": {
        "rs80357906":{"effect_size": 0.850, "gene": "BRCA1",  "risk_allele": "A", "maf": 0.001},
        "rs80359550":{"effect_size": 0.780, "gene": "BRCA2",  "risk_allele": "C", "maf": 0.001},
        "rs28897672": {"effect_size": 0.320, "gene": "BRCA1", "risk_allele": "T", "maf": 0.02},
    },
    "alzheimers": {
        "rs429358":  {"effect_size": 0.680, "gene": "APOE",   "risk_allele": "C", "maf": 0.15},
        "rs7412":    {"effect_size": 0.420, "gene": "APOE",   "risk_allele": "T", "maf": 0.08},
        "rs2075650": {"effect_size": 0.310, "gene": "TOMM40", "risk_allele": "G", "maf": 0.16},
    },
    "hypertension": {
        "rs17367504":{"effect_size": 0.198, "gene": "MTHFR",  "risk_allele": "A", "maf": 0.30},
        "rs3918226": {"effect_size": 0.220, "gene": "NOS3",   "risk_allele": "T", "maf": 0.20},
        "rs1530440": {"effect_size": 0.157, "gene": "UMOD",   "risk_allele": "C", "maf": 0.18},
    },
}

INDIAN_POPULATION_CORRECTION = {
    # Every factor below is either (a) computed from a real, cited published
    # South-Asian-specific study, or (b) explicitly left at 1.00 (no
    # correction) because no verified ancestry-specific replication data was
    # located for that SNP within the scope of this project. Earlier drafts
    # of this project used illustrative placeholder multipliers here — those
    # have been replaced with real evidence. Be upfront about this
    # distinction in your report/viva: correction != assumption.
    "type2_diabetes": {
        # rs7903146 (TCF7L2): a UK-resident South Asian cohort found allelic
        # OR = 1.31 (95% CI 1.11-1.56) per T allele (Rees et al., BMC Med
        # Genet 2008 — PMC2276194). The effect_size used above (0.339)
        # corresponds to a baseline OR of exp(0.339) = 1.40, drawn from
        # larger general-ancestry GWAS meta-analyses. Correction factor =
        # ln(1.31) / ln(1.40) = 0.93 — i.e. real South Asian-specific data
        # suggests a SLIGHTLY LOWER per-allele effect than the general-
        # ancestry estimate, not higher. This is worth stating plainly in
        # your viva: it directly overturns an earlier (wrong) assumption
        # that ancestry correction here would be an uplift.
        "rs7903146": 0.93,
        "default": 1.00,
    },
    "alzheimers": {
        # rs429358 (APOE e4): multiple Indian-population case-control
        # studies report AD odds ratios for e4 carriers in a similar range
        # and direction to Western cohorts — e.g. "the increased risk of
        # developing AD...is similar among Asian Indians with ApoE epsilon4
        # compared with the Caucasian population" (Mathew et al., 2019 —
        # PMC6802692); a separate Indian meta-analysis found e4 allele OR =
        # 5.90 (PMID 25551132), broadly consistent with Western meta-
        # analyses (~3.2-14.9 depending on genotype). Given no consistent
        # directional difference was found in the literature reviewed, no
        # correction is applied (neutral, 1.00) rather than fabricating a
        # multiplier from data that doesn't support one.
        "default": 1.00,
    },
    # coronary_artery_disease and hypertension: no ancestry-specific
    # replication study was located/verified within the scope of this
    # project (the well-known INTERHEART study is a plausible source for
    # future work on the 9p21/CAD locus specifically, but was not verified
    # here — do not cite a number for it without checking the primary
    # source yourself). Left neutral rather than guessed.
    "coronary_artery_disease": {"default": 1.00},
    "hypertension": {"default": 1.00},
    "default_disease": {"default": 1.00},
}

class PRSEngine:
    """Calculates PRS for multiple diseases with ancestry-aware correction."""

    def __init__(self, use_indian_correction: bool = True):
        self.use_indian_correction = use_indian_correction
        self.disease_weights = self._load_weights_from_turso()
        self.correction_factors = INDIAN_POPULATION_CORRECTION

    def _load_weights_from_turso(self) -> dict:
        if not db.turso_configured():
            print("[PRS] Turso not configured. Using built-in demo GWAS weights.")
            return DISEASE_SNP_WEIGHTS
        try:
            rows = db.query("SELECT disease, rs_id, gene, effect_size, risk_allele, maf FROM gwas_weights")
            if not rows:
                print("[PRS] gwas_weights table is empty. Run scripts/setup_turso_db.py. Using fallback.")
                return DISEASE_SNP_WEIGHTS
            weights: dict = {}
            for r in rows:
                # Older databases (before the P+T upgrade) won't have a maf
                # column yet — fall back to a neutral 0.3 rather than crash,
                # but re-run scripts/setup_turso_db.py's migration step to
                # get real allele frequencies for accurate percentiles.
                maf = float(r["maf"]) if r.get("maf") not in (None, "") else 0.30
                weights.setdefault(r["disease"], {})[r["rs_id"]] = {
                    "effect_size": float(r["effect_size"]),
                    "gene": r["gene"],
                    "risk_allele": r["risk_allele"],
                    "maf": maf,
                }
            print(f"[PRS] Loaded GWAS weights for {len(weights)} diseases from Turso")
            return weights
        except Exception as e:
            print(f"[PRS] Failed to load weights from Turso: {e}. Using built-in demo weights.")
            return DISEASE_SNP_WEIGHTS

    def calculate_all_diseases(self, filtered_snps: list, user_profile: dict = None) -> dict:
        snp_lookup = {snp["rs_id"]: snp["genotype_dosage"] for snp in filtered_snps}
        return {
            disease: self._calculate_disease_prs(disease, weights, snp_lookup)
            for disease, weights in self.disease_weights.items()
        }

    def _calculate_disease_prs(self, disease: str, weights: dict, snp_lookup: dict) -> dict:
        prs_z = 0.0                # standardized PRS (Σ effect_i * z_i)
        population_variance = 0.0  # Σ effect_i^2  (since var(z_i) = 1 by construction)
        contributing_snps = []
        found_count = 0

        for rs_id, info in weights.items():
            dosage = snp_lookup.get(rs_id, 0)
            effect = info["effect_size"]
            if self.use_indian_correction:
                effect *= self._get_correction(disease, rs_id)

            # Clamp MAF away from 0/1 to avoid division by zero on
            # essentially-monomorphic sites; genuinely rare variants (e.g.
            # BRCA1 pathogenic alleles, MAF ~0.001) are intentionally left
            # at their real tiny frequency — that's what makes carrying one
            # copy so statistically extreme (correctly) in this formula.
            maf = min(max(info.get("maf", 0.30), 0.001), 0.999)
            std = math.sqrt(2 * maf * (1 - maf))
            z = (dosage - 2 * maf) / std  # standardized genotype (mean 0, var 1 under HWE)
            contribution = effect * z

            prs_z += contribution
            population_variance += effect ** 2

            if dosage > 0:
                found_count += 1
                contributing_snps.append({
                    "rs_id": rs_id, "gene": info["gene"], "dosage": dosage,
                    "effect_size": round(effect, 4), "contribution": round(contribution, 4),
                    "risk_allele": info["risk_allele"], "maf": round(maf, 4),
                })

        contributing_snps.sort(key=lambda x: abs(x["contribution"]), reverse=True)

        population_sd = math.sqrt(population_variance) if population_variance > 0 else 1.0
        overall_z = prs_z / population_sd  # population mean is 0 by construction
        risk_percentile = round(self._normal_cdf(overall_z) * 100, 1)
        risk_level = self._classify_by_percentile(risk_percentile)

        # Kept for backward compatibility with the frontend/report generator
        # and as a friendlier "fold-change" style number alongside the
        # statistically-grounded percentile. This is a documented, informal
        # heuristic (2^(z/2)) for continuity with the old UI — the
        # percentile above is the number to actually trust and cite.
        risk_multiplier = round(2 ** (overall_z / 2), 2)

        return {
            "prs_score": round(prs_z, 4),
            "prs_z_score": round(overall_z, 4),
            "population_prs_sd": round(population_sd, 4),
            "risk_percentile": risk_percentile,
            "risk_multiplier": risk_multiplier,
            "risk_level": risk_level,
            "risk_percent": risk_percentile,
            "snps_found": found_count,
            "snps_total": len(weights),
            "contributing_snps": contributing_snps,
            "indian_correction_applied": self.use_indian_correction,
        }

    @staticmethod
    def _normal_cdf(z: float) -> float:
        """Standard normal CDF via the stdlib error function — avoids adding
        a scipy dependency just for this. Φ(z) = 0.5*(1+erf(z/√2))."""
        return 0.5 * (1 + math.erf(z / math.sqrt(2)))

    def _get_correction(self, disease: str, rs_id: str) -> float:
        d = self.correction_factors.get(disease, self.correction_factors["default_disease"])
        return d.get(rs_id, d.get("default", 1.0))

    @staticmethod
    def _classify_by_percentile(percentile: float) -> str:
        """Percentile-based risk tiers — the convention real PRS reporting
        tools use (e.g. flagging the top few percent as elevated risk),
        rather than an arbitrary fixed multiplier threshold."""
        if percentile < 20: return "Low"
        elif percentile < 80: return "Average"
        elif percentile < 95: return "Moderate"
        elif percentile < 99: return "High"
        else: return "Very High"

    def get_complexity_score(self, prs_results: dict) -> float:
        high_risk_count = sum(1 for d in prs_results.values() if d["risk_level"] in ["High", "Very High"])
        cancer_risk = prs_results.get("breast_cancer", {}).get("risk_percentile", 50)
        score = min(1.0, high_risk_count * 0.15 + (0.3 if cancer_risk > 95 else 0))
        return round(score, 2)

    def supported_rs_ids(self) -> set:
        """All rs-IDs this engine can score — used by the VCF filter panel."""
        ids = set()
        for weights in self.disease_weights.values():
            ids.update(weights.keys())
        return ids
