"""
GeneRisk — SHAP Explainability Engine
======================================
Generates gene-level contribution waterfall charts.

Two modes:
  - REAL SHAP (preferred): if a trained XGBoost model exists for a disease
    (backend/app/ml_models/, produced by scripts/train_shap_models.py),
    uses shap.TreeExplainer to compute actual Shapley values against that
    model. This is what makes "SHAP-based explainable AI" technically
    accurate rather than aspirational.
  - Approximation (fallback): if no trained model is found for a disease,
    falls back to using the raw PRS per-SNP contribution as a SHAP-style
    visual proxy, same as before — the app still works, just with a
    clearly-logged lower-fidelity explanation.
"""
import json
import os
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import io
import base64

MODEL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ml_models")

try:
    import xgboost as xgb
    import shap as shap_lib
    SHAP_AVAILABLE = True
except ImportError:
    SHAP_AVAILABLE = False
    print("[SHAP] xgboost/shap not installed — real SHAP disabled, using PRS-contribution "
          "approximation only. Run: pip install xgboost shap")


class SHAPExplainer:
    def __init__(self):
        self._models: dict = {}      # disease -> (xgb.Booster, TreeExplainer)
        self._feature_orders: dict = {}  # disease -> [rs_id, ...] in training order
        self._load_trained_models()

    def _load_trained_models(self):
        if not SHAP_AVAILABLE or not os.path.isdir(MODEL_DIR):
            return
        for fname in os.listdir(MODEL_DIR):
            if not fname.endswith("_xgb.json"):
                continue
            disease = fname[: -len("_xgb.json")]
            features_path = os.path.join(MODEL_DIR, f"{disease}_features.json")
            if not os.path.exists(features_path):
                continue
            try:
                model = xgb.XGBClassifier()
                model.load_model(os.path.join(MODEL_DIR, fname))
                with open(features_path) as f:
                    feature_order = json.load(f)
                self._models[disease] = (model, shap_lib.TreeExplainer(model))
                self._feature_orders[disease] = feature_order
                print(f"[SHAP] Loaded REAL trained model for {disease} "
                      f"({len(feature_order)} features)")
            except Exception as e:
                print(f"[SHAP] Failed to load model for {disease}: {e}")

    def _real_shap_values(self, disease: str, contributing_snps: list) -> dict | None:
        """Returns {rs_id: real_shap_value} for the SNPs present in
        contributing_snps, or None if no trained model exists for this
        disease (caller should fall back to the PRS-contribution proxy)."""
        if disease not in self._models:
            return None
        model, explainer = self._models[disease]
        feature_order = self._feature_orders[disease]

        dosage_map = {s["rs_id"]: s["dosage"] for s in contributing_snps}
        x = np.array([[dosage_map.get(rs_id, 0) for rs_id in feature_order]])

        try:
            shap_values = explainer.shap_values(x)
            if isinstance(shap_values, list):  # some SHAP versions return a list per class
                shap_values = shap_values[-1]
            return {rs_id: float(shap_values[0][i]) for i, rs_id in enumerate(feature_order)}
        except Exception as e:
            print(f"[SHAP] Real SHAP computation failed for {disease}: {e}. Falling back.")
            return None

    def generate_waterfall_chart(
        self, disease: str, contributing_snps: list, base_value: float = 1.0
    ) -> str:
        if not contributing_snps:
            return ""

        real_values = self._real_shap_values(disease, contributing_snps)
        shap_mode = "real" if real_values is not None else "approximate"
        if shap_mode == "approximate":
            print(f"[SHAP] {disease}: no trained model found — using PRS-contribution "
                  f"approximation. Run scripts/train_shap_models.py to enable real SHAP.")

        # Build the (gene, rs_id, value) tuples the chart draws, using real
        # Shapley values where available, else the original PRS-contribution proxy.
        snps = sorted(
            contributing_snps,
            key=lambda s: abs(real_values.get(s["rs_id"], s["contribution"]))
            if real_values else abs(s["contribution"]),
            reverse=True,
        )[:8]
        genes = [s["gene"] for s in snps]
        rs_ids = [s["rs_id"] for s in snps]
        contributions = [
            real_values.get(s["rs_id"], s["contribution"]) if real_values else s["contribution"]
            for s in snps
        ]

        fig, ax = plt.subplots(figsize=(10, 5))
        fig.patch.set_facecolor("#FAFAFA")
        ax.set_facecolor("#FAFAFA")

        colors = ["#E24B4A" if c > 0 else "#1D9E75" for c in contributions]
        bars = ax.barh([f"{g}\n({r})" for g, r in zip(genes, rs_ids)], contributions,
                        color=colors, edgecolor="white", linewidth=0.5, height=0.6)

        ax.axvline(x=0, color="#444441", linewidth=0.8)
        xlabel = ("SHAP value — actual Shapley contribution to predicted risk (log-odds)"
                  if shap_mode == "real" else
                  "PRS contribution (approximation — no trained model for this disease yet)")
        ax.set_xlabel(xlabel, fontsize=10, color="#444441")
        title_suffix = "" if shap_mode == "real" else " *"
        ax.set_title(f"Gene Contributions — {disease.replace('_', ' ').title()}{title_suffix}",
                     fontsize=13, fontweight="bold", color="#1F3864", pad=12)

        for bar, val in zip(bars, contributions):
            label = f"+{val:.3f}" if val > 0 else f"{val:.3f}"
            x_pos = val + 0.005 if val >= 0 else val - 0.005
            ax.text(x_pos, bar.get_y() + bar.get_height() / 2, label,
                    va="center", ha="left" if val >= 0 else "right", fontsize=9, color="#444441")

        ax.legend(handles=[mpatches.Patch(color="#E24B4A", label="Increases risk"),
                            mpatches.Patch(color="#1D9E75", label="Decreases risk")],
                   loc="lower right", fontsize=9)
        for spine in ["top", "right"]:
            ax.spines[spine].set_visible(False)
        for spine in ["left", "bottom"]:
            ax.spines[spine].set_color("#CCCCCC")
        ax.tick_params(colors="#666666")
        plt.tight_layout()

        buf = io.BytesIO()
        plt.savefig(buf, format="png", dpi=150, bbox_inches="tight", facecolor="#FAFAFA")
        buf.seek(0)
        img_base64 = base64.b64encode(buf.read()).decode("utf-8")
        plt.close(fig)
        return f"data:image/png;base64,{img_base64}"

    def generate_all_charts(self, prs_results: dict) -> dict:
        charts = {}
        for disease, data in prs_results.items():
            if data.get("contributing_snps"):
                charts[disease] = self.generate_waterfall_chart(
                    disease, data["contributing_snps"], data.get("risk_percentile", 50.0))
        return charts

    def shap_mode(self, disease: str) -> str:
        """'real' if a trained model backs this disease's SHAP values, else 'approximate'."""
        return "real" if disease in self._models else "approximate"

    def get_text_explanation(self, disease: str, prs_data: dict) -> str:
        snps = prs_data.get("contributing_snps", [])
        if not snps:
            return f"No significant genetic variants found for {disease}."
        top = snps[0]
        explanation = (f"For {disease.replace('_', ' ')}, your highest contributing gene is "
                       f"{top['gene']} (variant {top['rs_id']}) with a contribution of "
                       f"{top['contribution']:.3f}. ")
        if len(snps) > 1:
            second = snps[1]
            explanation += (f"The second contributor is {second['gene']} ({second['rs_id']}) "
                            f"with {second['contribution']:.3f}. ")
        risk = prs_data.get("risk_level", "Unknown")
        multiplier = prs_data.get("risk_multiplier", 1.0)
        explanation += (f"Overall, your genetic risk is {multiplier}x the population average, "
                        f"classified as {risk}.")
        return explanation
