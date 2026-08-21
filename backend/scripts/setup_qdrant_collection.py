"""
GeneRisk — Qdrant Setup Script
=================================
Run once after creating a free cluster at https://cloud.qdrant.io:

    1. Sign up, create a cluster (free tier: 1GB RAM / 4GB disk, forever free)
    2. Copy the cluster URL and API key into backend/.env
       (QDRANT_URL, QDRANT_API_KEY)
    3. python -m scripts.setup_qdrant_collection

This seeds the RAG knowledge base with OMIM/PubMed-style summaries for
the 5 diseases. To go further, chunk real OMIM/PubMed abstracts and call
vector_store.upsert_documents() the same way.
"""
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import vector_store

KNOWLEDGE_CHUNKS = {
    "type2_diabetes": [
        "Type 2 Diabetes is influenced by variants in TCF7L2, KCNJ11, and PPARG genes. "
        "TCF7L2 (rs7903146) is the strongest common genetic risk factor, increasing risk "
        "by roughly 1.4x per risk allele copy.",
        "Lifestyle interventions including diet modification and physical activity reduce "
        "type 2 diabetes incidence by about 58% even in individuals with high genetic risk "
        "(Diabetes Prevention Program, 2002). Metformin is first-line pharmacotherapy; "
        "HbA1c screening is recommended annually for at-risk individuals.",
    ],
    "coronary_artery_disease": [
        "Coronary artery disease (CAD) has strong genetic components in CDKN2B, LPA, and "
        "APOB genes. The 9p21 locus (rs1333049) increases CAD risk independently of "
        "traditional risk factors like cholesterol and blood pressure.",
        "Statins are highly effective in high genetic-risk individuals. Lifestyle "
        "modification — Mediterranean diet, regular aerobic exercise, and smoking "
        "cessation — meaningfully lowers CAD risk regardless of genetic background.",
    ],
    "breast_cancer": [
        "BRCA1 and BRCA2 pathogenic variants confer roughly 50-85% lifetime risk of "
        "breast cancer. Annual MRI screening is recommended for confirmed BRCA1/2 "
        "carriers starting around age 25.",
        "Risk-reducing options for high-risk carriers include prophylactic mastectomy "
        "(reduces risk by over 90%) and chemoprevention with agents such as tamoxifen, "
        "discussed with a genetic counsellor and oncologist.",
    ],
    "alzheimers": [
        "The APOE e4 allele (rs429358) is the strongest common genetic risk factor for "
        "late-onset Alzheimer's disease. One copy raises risk roughly 3-4x; two copies "
        "raise it 8-12x compared to non-carriers.",
        "Physical exercise, ongoing cognitive engagement, and a Mediterranean-style diet "
        "show protective associations with cognitive decline, even among APOE e4 carriers. "
        "Current treatments are largely symptomatic, so early risk awareness supports "
        "earlier lifestyle intervention.",
    ],
    "hypertension": [
        "Hypertension has a polygenic basis with contributing variants in MTHFR, NOS3, "
        "and AGT genes, none individually large-effect.",
        "First-line lifestyle recommendations include the DASH diet, sodium restriction "
        "below 2.3g/day, and regular aerobic exercise. First-line medications include ACE "
        "inhibitors, ARBs, thiazide diuretics, and calcium channel blockers; target blood "
        "pressure is typically below 130/80 mmHg.",
    ],
}


def main():
    documents, metadata, ids = [], [], []
    idx = 0
    for disease, chunks in KNOWLEDGE_CHUNKS.items():
        for chunk in chunks:
            documents.append(chunk)
            metadata.append({"disease": disease})
            ids.append(idx)
            idx += 1

    print(f"[SETUP] Upserting {len(documents)} knowledge chunks into Qdrant "
          f"(embeddings computed locally via fastembed — first run downloads the "
          f"~130MB model once)...")
    vector_store.upsert_documents(documents, metadata, ids)
    print("[SETUP] Done. Test with: python -c \"from app import vector_store; "
          "print(vector_store.search('diabetes genetic risk', k=2))\"")


if __name__ == "__main__":
    main()
