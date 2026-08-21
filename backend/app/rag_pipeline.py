"""
GeneRisk — RAG Pipeline
=======================
Retrieval-Augmented Generation using:
- Qdrant Cloud (vector store of OMIM + PubMed + GWAS summaries)
- fastembed (lightweight ONNX embeddings, via vector_store.py)
- LLaMA 3.1 via Groq (free LLM), called directly with the `groq` SDK

LangChain was intentionally removed — direct SDK calls use far less RAM,
which matters on Render's free 512MB tier.
"""
import os
from dotenv import load_dotenv
from . import vector_store

load_dotenv()

try:
    from groq import Groq
    GROQ_AVAILABLE = True
except ImportError:
    GROQ_AVAILABLE = False
    print("[RAG] groq package not installed. Run: pip install groq")

# ─── Fallback knowledge (used if Qdrant is unreachable/empty) ────────────────
FALLBACK_KNOWLEDGE = {
    "type2_diabetes": """Type 2 Diabetes is influenced by variants in TCF7L2, KCNJ11, and PPARG genes.
TCF7L2 (rs7903146) is the strongest genetic risk factor, increasing risk by 1.4x per allele.
Lifestyle interventions including diet modification and physical activity reduce risk by 58%
even in high genetic risk individuals (Diabetes Prevention Program, 2002).
Metformin is first-line pharmacotherapy. HbA1c screening recommended annually.""",
    "coronary_artery_disease": """Coronary artery disease (CAD) has strong genetic components in CDKN2B, LPA, and APOB genes.
The 9p21 locus (rs1333049) increases CAD risk independently of traditional risk factors.
Statins are highly effective in high-risk individuals. Regular lipid screening recommended.
Lifestyle modification: Mediterranean diet, aerobic exercise, smoking cessation.""",
    "breast_cancer": """BRCA1 and BRCA2 mutations confer 50-85% lifetime risk of breast cancer.
Annual MRI screening recommended for BRCA1/2 carriers from age 25.
Prophylactic mastectomy reduces risk by >90%. Tamoxifen chemoprevention available.""",
    "alzheimers": """APOE e4 allele (rs429358) is the strongest genetic risk factor for late-onset Alzheimer's.
One copy increases risk 3-4x; two copies increase risk 8-12x.
Physical exercise, cognitive engagement, and Mediterranean diet show protective effects.""",
    "hypertension": """Hypertension has polygenic basis with variants in MTHFR, NOS3, and AGT genes.
Lifestyle modifications: DASH diet, sodium restriction (<2.3g/day), aerobic exercise.
First-line medications: ACE inhibitors, ARBs, thiazide diuretics, calcium channel blockers.""",
}


class RAGPipeline:
    """Semi-agentic RAG pipeline for genomic report generation."""

    def __init__(self):
        self.groq_api_key = os.getenv("GROQ_API_KEY")
        self.model_name = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant")
        self.llm = None
        self.vectorstore_ready = vector_store.qdrant_configured()
        self._initialize()

    def _initialize(self):
        if self.groq_api_key and GROQ_AVAILABLE:
            try:
                self.llm = Groq(api_key=self.groq_api_key)
                print("[RAG] Groq client initialized")
            except Exception as e:
                print(f"[RAG] Groq init failed: {e}")
        else:
            print("[RAG] No GROQ_API_KEY found. Add it to .env")

        if self.vectorstore_ready:
            try:
                vector_store.ensure_collection()
                print("[RAG] Qdrant collection ready")
            except Exception as e:
                print(f"[RAG] Qdrant init failed: {e}. Using fallback knowledge.")
                self.vectorstore_ready = False
        else:
            print("[RAG] QDRANT_URL not set. Using built-in fallback knowledge.")

    def retrieve_evidence(self, disease: str) -> str:
        if self.vectorstore_ready:
            try:
                query = f"{disease.replace('_', ' ')} genetic risk treatment prevention"
                docs = vector_store.search(query, k=3)
                if docs:
                    return "\n\n".join(docs)
            except Exception as e:
                print(f"[RAG] Qdrant retrieval failed: {e}. Using fallback.")
        return FALLBACK_KNOWLEDGE.get(disease, f"General information about {disease}.")

    def generate_disease_explanation(self, disease: str, prs_data: dict, shap_text: str,
                                      evidence: str, user_profile: dict = None) -> str:
        age = user_profile.get("age", "unknown") if user_profile else "unknown"
        sex = user_profile.get("sex", "unknown") if user_profile else "unknown"

        prompt = f"""You are a genetic counsellor assistant. Explain the following genomic risk
finding to a patient in clear, simple English. Be accurate, empathetic, and helpful.

PATIENT PROFILE:
- Age: {age}, Sex: {sex}
- Disease assessed: {disease.replace("_", " ").title()}

GENETIC RISK FINDING:
- Risk level: {prs_data.get("risk_level", "Unknown")}
- Risk multiplier: {prs_data.get("risk_multiplier", 1.0)}x population average
- Gene contributions: {shap_text}

EVIDENCE FROM RESEARCH:
{evidence}

INSTRUCTIONS:
1. Explain what this risk finding means in 2-3 sentences (no medical jargon)
2. Mention the top contributing gene and why it matters
3. Give 3 specific, evidence-based lifestyle recommendations
4. State clearly: this is a RISK INDICATOR, not a diagnosis
5. Recommend consulting a doctor for clinical interpretation
6. Keep total response under 200 words

RESPONSE:"""

        if self.llm:
            try:
                resp = self.llm.chat.completions.create(
                    model=self.model_name,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.1,
                    max_tokens=500,
                )
                return resp.choices[0].message.content
            except Exception as e:
                print(f"[RAG] Groq call failed: {e}")

        return self._fallback_explanation(disease, prs_data)

    def _fallback_explanation(self, disease: str, prs_data: dict) -> str:
        risk = prs_data.get("risk_level", "Unknown")
        mult = prs_data.get("risk_multiplier", 1.0)
        return (
            f"Your genetic risk for {disease.replace('_', ' ')} is classified as "
            f"{risk} ({mult}x the population average). This is based on your specific "
            f"gene variants. Please consult a doctor or genetic counsellor for clinical "
            f"interpretation. This is a risk indicator, not a diagnosis."
        )


class AgentPipeline:
    """Decides which tools to call (retrieve → SHAP text → generate) per disease."""

    def __init__(self, rag: RAGPipeline):
        self.rag = rag

    def process(self, prs_results: dict, shap_explanations: dict, user_profile: dict) -> dict:
        explanations = {}
        for disease, prs_data in prs_results.items():
            print(f"[AGENT] Processing {disease}...")
            evidence = self.rag.retrieve_evidence(disease)
            shap_text = shap_explanations.get(disease, "No gene attribution available.")
            explanation = self.rag.generate_disease_explanation(
                disease, prs_data, shap_text, evidence, user_profile
            )
            explanations[disease] = {
                "explanation": explanation,
                "evidence_retrieved": len(evidence) > 50,
                "llm_used": self.rag.llm is not None,
            }
        return explanations
