"""
GeneRisk — Synthetic Cohort Generator
=========================================
Real genome-wide association datasets with LINKED PHENOTYPE OUTCOMES (i.e.
"this specific person's genotype + whether they actually got the disease")
require biobank access (UK Biobank, AllOfUs, etc.) with an application/
approval process — not something obtainable for a college project on a
deadline.

To still be able to train a real model and report a REAL, MEASURED AUC-ROC
(rather than quoting a number from someone else's paper as if it were our
own result), this script generates a semi-synthetic cohort:

  1. Genotype dosages are sampled per-SNP from a binomial distribution at a
     randomly assigned realistic minor allele frequency (0.15-0.45).
  2. Lifestyle features (BMI, smoking, exercise, family history, age) are
     sampled from realistic distributions.
  3. Labels are generated from a KNOWN risk function: the same GWAS effect
     sizes used elsewhere in this project, plus lifestyle terms, plus
     Gaussian noise representing unmeasured factors, passed through a
     sigmoid.

IMPORTANT — be upfront about this in your report: because the label-
generating function uses the same effect sizes the model is trained to
recover, the AUC-ROC this produces demonstrates that "the training and
evaluation PIPELINE correctly recovers a known signal" — it is NOT a
clinical validation result and should not be presented as one. Real
external validation would need an actual biobank cohort.
"""
import os
import sys
import numpy as np
import pandas as pd

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.prs_engine import DISEASE_SNP_WEIGHTS

RANDOM_SEED = 42
N_SAMPLES = 4000
OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")

LIFESTYLE_BETAS = {
    "smoking": 0.40, "sedentary": 0.30, "family_history": 0.50,
    "bmi_obese": 0.35, "age_over50": 0.20,
}


def generate_cohort(disease: str, weights: dict, n: int, rng: np.random.Generator) -> pd.DataFrame:
    rs_ids = list(weights.keys())
    mafs = {rs_id: rng.uniform(0.15, 0.45) for rs_id in rs_ids}

    data = {}
    linear_risk = np.zeros(n)
    for rs_id, info in weights.items():
        dosage = rng.binomial(2, mafs[rs_id], size=n)
        data[rs_id] = dosage
        linear_risk += info["effect_size"] * dosage

    bmi = np.clip(rng.normal(26, 4, size=n), 15, 45)
    smoking = rng.binomial(1, 0.20, size=n)
    exercise_days = rng.integers(0, 8, size=n)
    sedentary = (exercise_days < 2).astype(int)
    family_history = rng.binomial(1, 0.25, size=n)
    age = rng.uniform(25, 75, size=n)
    bmi_obese = (bmi >= 30).astype(int)
    age_over50 = (age > 50).astype(int)

    linear_risk += (
        LIFESTYLE_BETAS["smoking"] * smoking
        + LIFESTYLE_BETAS["sedentary"] * sedentary
        + LIFESTYLE_BETAS["family_history"] * family_history
        + LIFESTYLE_BETAS["bmi_obese"] * bmi_obese
        + LIFESTYLE_BETAS["age_over50"] * age_over50
    )

    # Calibrate intercept so baseline prevalence is roughly 20-30%
    intercept = -np.median(linear_risk) - 0.5
    noise = rng.normal(0, 0.5, size=n)
    logit = intercept + linear_risk + noise
    prob = 1 / (1 + np.exp(-logit))
    label = rng.binomial(1, prob)

    data.update({
        "bmi": bmi, "smoking": smoking, "sedentary": sedentary,
        "family_history": family_history, "age": age, "label": label,
    })
    df = pd.DataFrame(data)
    print(f"[SYNTH] {disease}: {n} samples, prevalence={label.mean():.1%}, "
          f"{len(rs_ids)} SNPs, MAFs={[round(v,2) for v in mafs.values()]}")
    return df


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    rng = np.random.default_rng(RANDOM_SEED)
    for disease, weights in DISEASE_SNP_WEIGHTS.items():
        df = generate_cohort(disease, weights, N_SAMPLES, rng)
        out_path = os.path.join(OUT_DIR, f"synthetic_cohort_{disease}.csv")
        df.to_csv(out_path, index=False)
        print(f"[SYNTH] Saved {out_path}")


if __name__ == "__main__":
    main()
