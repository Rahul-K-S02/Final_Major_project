"""
GeneRisk — FastAPI Backend
============================
Deploy on Render (free tier). Your Vercel frontend calls this via API.

Endpoints:
  POST /analyze  — main analysis endpoint (accepts VCF upload or pre-filtered JSON)
  GET  /health   — health check (reports whether Groq/Turso/Qdrant are reachable)
"""
import os
import sys
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError
from dotenv import load_dotenv

load_dotenv()

from .models import AnalysisRequest, AnalysisResponse, FilteredSNP, UserProfile
from .prs_engine import PRSEngine
from .shap_explainer import SHAPExplainer
from .lifestyle_fusion import LifestyleFusion
from .vcf_parser import VCFEdgeFilter
from .rag_pipeline import RAGPipeline, AgentPipeline
from .report_generator import ReportGenerator
from . import db, vector_store

app = FastAPI(
    title="GeneRisk API",
    description="AI-Powered Genomic Risk Intelligence System — JNNCE B13",
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.getenv("FRONTEND_URL", "http://localhost:3000").split(",") if o.strip()],
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── Initialize components (Turso + Qdrant clients are lazy — first real
#     query triggers the connection, so a slow cold start doesn't happen
#     for requests that don't need them) ─────────────────────────────────
prs_engine = PRSEngine(use_indian_correction=True)
shap_explainer = SHAPExplainer()
lifestyle_fusion = LifestyleFusion()
filter_agent = VCFEdgeFilter()
rag = RAGPipeline()
agent = AgentPipeline(rag)
report_gen = ReportGenerator()


@app.post("/analyze", response_model=AnalysisResponse)
async def analyze_genomic_risk(
    request: Optional[AnalysisRequest] = None,
    file: Optional[UploadFile] = File(default=None),
    user_profile: Optional[str] = Form(default=None),
):
    import time
    start = time.time()
    report_id = str(uuid.uuid4())[:8].upper()
    print(f"\n[API] New analysis request — ID: {report_id}")

    if file is not None:
        temp_path = None
        try:
            filename = Path(file.filename or "upload.vcf").name
            if Path(filename).suffix.lower() not in {".vcf", ".txt"}:
                raise HTTPException(status_code=415, detail="Upload a plain-text .vcf file")

            max_bytes = int(os.getenv("MAX_VCF_UPLOAD_BYTES", str(50 * 1024 * 1024)))
            contents = await file.read(max_bytes + 1)
            if not contents:
                raise HTTPException(status_code=422, detail="The uploaded VCF file is empty")
            if len(contents) > max_bytes:
                raise HTTPException(status_code=413, detail=f"VCF files must be at most {max_bytes // 1024 // 1024} MB")

            # /tmp is the only writable dir on Render's free tier and is
            # wiped on every restart — nothing here is persisted.
            temp_dir = Path("/tmp/generisk_uploads")
            temp_dir.mkdir(parents=True, exist_ok=True)
            temp_path = temp_dir / f"{report_id}_{filename}"
            temp_path.write_bytes(contents)

            edge_result = filter_agent.parse_and_filter(str(temp_path))
            filtered_snps = edge_result.get("filtered_snps", [])
            edge_stats = edge_result.get("stats", {})
            if not filtered_snps:
                raise HTTPException(status_code=422, detail="No supported clinical variants were found in this VCF file")

            profile_data = {"age": 30, "sex": "unknown", "ancestry": "south_asian", "bmi": None,
                             "smoking": False, "alcohol": False, "exercise_days_per_week": 3,
                             "diet_type": "balanced", "family_history": [], "existing_conditions": []}
            if user_profile:
                try:
                    parsed = json.loads(user_profile)
                    if not isinstance(parsed, dict):
                        raise HTTPException(status_code=422, detail="user_profile must be a JSON object")
                    profile_data.update(parsed)
                except json.JSONDecodeError:
                    raise HTTPException(status_code=422, detail="user_profile must be valid JSON")

            try:
                request_for_analysis = AnalysisRequest(
                    filtered_snps=[FilteredSNP(**s) for s in filtered_snps],
                    user_profile=UserProfile(**profile_data),
                    edge_stats=edge_stats,
                )
            except ValidationError as exc:
                raise HTTPException(status_code=422, detail=exc.errors()) from exc
        finally:
            await file.close()
            if temp_path and temp_path.exists():
                temp_path.unlink()
    else:
        if request is None:
            raise HTTPException(status_code=400, detail="Provide either a JSON payload or an uploaded VCF file")
        request_for_analysis = request

    snps = [s.model_dump() for s in request_for_analysis.filtered_snps]
    profile = request_for_analysis.user_profile.model_dump()

    try:
        print("[API] Step 1: PRS...")
        prs_results = prs_engine.calculate_all_diseases(snps, profile)

        print("[API] Step 2: SHAP charts...")
        shap_charts = shap_explainer.generate_all_charts(prs_results)
        shap_text = {d: shap_explainer.get_text_explanation(d, data) for d, data in prs_results.items()}

        print("[API] Step 3: Lifestyle fusion...")
        lifestyle_scores = lifestyle_fusion.calculate_lifestyle_score(profile)
        fused_results = lifestyle_fusion.fuse_scores(prs_results, lifestyle_scores)

        print("[API] Step 4: RAG + LLM explanations...")
        explanations = agent.process(prs_results, shap_text, profile)
        for disease in explanations:
            explanations[disease]["shap_mode"] = shap_explainer.shap_mode(disease)

        print("[API] Step 5: PDF report...")
        pdf_base64 = report_gen.generate_pdf(
            report_id=report_id, prs_results=prs_results, fused_results=fused_results,
            explanations=explanations, shap_charts=shap_charts, user_profile=profile,
        )

        elapsed = round(time.time() - start, 2)
        print(f"[API] Done in {elapsed}s")

        return AnalysisResponse(
            report_id=report_id, prs_results=prs_results, fused_results=fused_results,
            shap_charts=shap_charts, explanations=explanations, pdf_base64=pdf_base64,
            processing_time_sec=elapsed, timestamp=datetime.now(timezone.utc).isoformat(),
        )
    except Exception as e:
        print(f"[API] ERROR: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/known-rs-ids")
def known_rs_ids():
    """
    Public whitelist of rs-IDs the PRS engine can score. Used by the local
    edge_filter_cli.py script so filtering of a large VCF happens entirely
    on the user's own machine — only this small ID list is downloaded, and
    only the (tiny) filtered result is ever uploaded back. No genomic data
    is exposed by this endpoint, only the panel of variant IDs we look for.
    """
    supported = sorted(prs_engine.supported_rs_ids())
    return {"rs_ids": supported, "count": len(supported)}


@app.get("/supported-panel")
def supported_panel():
    """
    Publishes which rs-IDs this deployment can score, and for which
    diseases. The edge CLI tool (edge_client/) fetches this once so its
    local filtering always matches whatever GWAS weights are currently
    loaded in Turso — no need to hardcode or manually sync a panel.
    """
    panel: dict = {}
    for disease, weights in prs_engine.disease_weights.items():
        for rs_id, info in weights.items():
            entry = panel.setdefault(rs_id, {"gene": info["gene"], "diseases": []})
            entry["diseases"].append(disease)
    return {"rs_ids": panel, "count": len(panel)}


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "groq_connected": rag.llm is not None,
        "turso_connected": db.turso_configured(),
        "qdrant_connected": vector_store.qdrant_configured(),
        "version": "2.0.0",
    }


@app.get("/")
def root():
    return {"project": "GeneRisk — AI-Powered Genomic Risk Intelligence", "team": "JNNCE Batch B13", "docs": "/docs"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=int(os.getenv("PORT", 8000)), reload=True)
