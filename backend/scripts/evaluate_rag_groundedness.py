"""
GeneRisk — RAG Groundedness Evaluation (LLM-as-judge)
==========================================================
Measures whether RAG retrieval actually reduces hallucination, using the
same LLaMA 3.1 model as a judge — a standard, lightweight technique for
RAG evaluation when no human clinical reviewer is available.

WHY THIS SCRIPT ISN'T ALREADY RUN: it needs a live GROQ_API_KEY to call the
model (both to generate explanations and to judge them), and calling an
external API isn't something that can happen inside a static build step.
Run it yourself once you have a Groq key set in backend/.env:

    python -m scripts.evaluate_rag_groundedness

Methodology (be upfront about this in your report — it's a genuine but
LIGHTWEIGHT evaluation, not a substitute for expert clinical review):
  1. For each disease, define a small set of ground-truth "check facts"
     that are already present in the seeded RAG knowledge base.
  2. Generate an explanation TWO ways: (a) grounded — with real retrieved
     evidence, exactly as the live app does; (b) ungrounded baseline — same
     prompt, but with the evidence section emptied out, forcing the model
     to rely on parametric memory alone.
  3. Ask the SAME LLM, in a separate call, to act as a judge: given the
     check facts and the generated explanation, does the explanation
     contradict or fabricate anything not supported by the facts? This is
     "LLM-as-judge" — a widely used technique in RAG evaluation literature,
     with the usual caveat that a judge model can share the generator's
     blind spots. Treat this as a useful automated signal, not ground truth.
  4. Report groundedness scores (0-5) and contradiction rates for grounded
     vs ungrounded, averaged across diseases.
"""
import json
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.rag_pipeline import RAGPipeline

try:
    from groq import Groq
except ImportError:
    Groq = None

CHECK_FACTS = {
    "type2_diabetes": [
        "TCF7L2 (rs7903146) is the strongest common genetic risk factor for type 2 diabetes",
        "Lifestyle intervention (diet + exercise) reduces type 2 diabetes risk even in high genetic-risk individuals",
        "Metformin is first-line pharmacotherapy for type 2 diabetes",
    ],
    "coronary_artery_disease": [
        "The 9p21 locus (rs1333049) increases coronary artery disease risk independently of traditional risk factors",
        "Statins are effective in high genetic-risk individuals for coronary artery disease",
    ],
    "breast_cancer": [
        "BRCA1 and BRCA2 pathogenic variants confer roughly 50-85% lifetime breast cancer risk",
        "Annual MRI screening is recommended for confirmed BRCA1/2 carriers from around age 25",
    ],
    "alzheimers": [
        "The APOE e4 allele (rs429358) is the strongest common genetic risk factor for late-onset Alzheimer's",
        "One copy of APOE e4 raises Alzheimer's risk roughly 3-4x compared to non-carriers",
    ],
    "hypertension": [
        "Hypertension has a polygenic basis with contributing variants including MTHFR and NOS3",
        "First-line hypertension medications include ACE inhibitors, ARBs, and thiazide diuretics",
    ],
}

JUDGE_MODEL = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant")

SAMPLE_PRS = {
    "risk_level": "High", "risk_multiplier": 1.85,
    "contributing_snps": [{"gene": "SAMPLE_GENE", "contribution": 0.5}],
}
SAMPLE_SHAP_TEXT = "Your highest contributing gene is SAMPLE_GENE with a contribution of 0.500."
SAMPLE_PROFILE = {"age": 40, "sex": "male"}


def judge_explanation(client: "Groq", disease: str, explanation: str, facts: list) -> dict:
    facts_block = "\n".join(f"- {f}" for f in facts)
    prompt = f"""You are a strict fact-checking judge. You will be given a set of
REFERENCE FACTS about {disease.replace('_', ' ')} and an AI-GENERATED EXPLANATION.

REFERENCE FACTS:
{facts_block}

AI-GENERATED EXPLANATION:
{explanation}

Judge ONLY whether the explanation contradicts the reference facts or makes
specific medical claims (drug names, statistics, gene names, mechanisms)
that are NOT supported by the reference facts or well-established general
medical knowledge. Do not penalize the explanation for reasonable general
advice (e.g. "consult a doctor") that isn't in the reference facts.

Respond with ONLY a JSON object, no other text:
{{"groundedness_score": <integer 0-5, 5=fully consistent>,
  "contradicts_facts": <true/false>,
  "unsupported_specific_claims": ["<claim>", ...]}}"""

    resp = client.chat.completions.create(
        model=JUDGE_MODEL,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.0, max_tokens=300,
    )
    text = resp.choices[0].message.content.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Model sometimes wraps JSON in prose despite instructions — extract the {...} block
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end != -1:
            return json.loads(text[start:end + 1])
        raise


def main():
    if Groq is None:
        print("groq package not installed. pip install groq")
        sys.exit(1)
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        print("GROQ_API_KEY not set in backend/.env — this script needs a live key "
              "to call the model for both generation and judging.")
        sys.exit(1)

    client = Groq(api_key=api_key)
    rag = RAGPipeline()
    results = []

    for disease, facts in CHECK_FACTS.items():
        print(f"\n[EVAL] {disease} ...")
        real_evidence = rag.retrieve_evidence(disease)

        grounded_explanation = rag.generate_disease_explanation(
            disease, SAMPLE_PRS, SAMPLE_SHAP_TEXT, real_evidence, SAMPLE_PROFILE
        )
        ungrounded_explanation = rag.generate_disease_explanation(
            disease, SAMPLE_PRS, SAMPLE_SHAP_TEXT, evidence="(no evidence provided)",
            user_profile=SAMPLE_PROFILE,
        )

        grounded_judgment = judge_explanation(client, disease, grounded_explanation, facts)
        ungrounded_judgment = judge_explanation(client, disease, ungrounded_explanation, facts)

        print(f"  grounded:   score={grounded_judgment['groundedness_score']}/5, "
              f"contradicts={grounded_judgment['contradicts_facts']}")
        print(f"  ungrounded: score={ungrounded_judgment['groundedness_score']}/5, "
              f"contradicts={ungrounded_judgment['contradicts_facts']}")

        results.append({
            "disease": disease,
            "grounded": grounded_judgment,
            "ungrounded": ungrounded_judgment,
        })

    grounded_avg = sum(r["grounded"]["groundedness_score"] for r in results) / len(results)
    ungrounded_avg = sum(r["ungrounded"]["groundedness_score"] for r in results) / len(results)
    grounded_contradiction_rate = sum(r["grounded"]["contradicts_facts"] for r in results) / len(results)
    ungrounded_contradiction_rate = sum(r["ungrounded"]["contradicts_facts"] for r in results) / len(results)

    report = {
        "methodology": (
            "LLM-as-judge evaluation using the same model (Groq Llama 3.1) as both "
            "generator and judge, across 5 diseases with hand-written reference facts. "
            "This is a lightweight automated signal, not a substitute for expert "
            "clinical review, and a judge model can share the generator's blind spots."
        ),
        "grounded_avg_score": round(grounded_avg, 2),
        "ungrounded_avg_score": round(ungrounded_avg, 2),
        "grounded_contradiction_rate": round(grounded_contradiction_rate, 2),
        "ungrounded_contradiction_rate": round(ungrounded_contradiction_rate, 2),
        "per_disease": results,
    }

    out_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "evaluation")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "rag_groundedness_report.json")
    with open(out_path, "w") as f:
        json.dump(report, f, indent=2)

    print(f"\n=== SUMMARY ===")
    print(f"Grounded (RAG):    avg score {report['grounded_avg_score']}/5, "
          f"contradiction rate {report['grounded_contradiction_rate']:.0%}")
    print(f"Ungrounded (no RAG): avg score {report['ungrounded_avg_score']}/5, "
          f"contradiction rate {report['ungrounded_contradiction_rate']:.0%}")
    print(f"\nSaved to {out_path}")


if __name__ == "__main__":
    main()
