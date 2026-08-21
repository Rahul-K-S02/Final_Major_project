"use client";

import { useState } from "react";
import { analyzeVcf, analyzeLargeVcf, downloadPdf, AnalysisResponse, UserProfile } from "@/lib/api";

const RISK_COLORS: Record<string, string> = {
  Low: "bg-low text-white",
  "Below Average": "bg-emerald-400 text-white",
  Average: "bg-gray-400 text-white",
  Moderate: "bg-amber-500 text-white",
  High: "bg-high text-white",
  "Very High": "bg-red-700 text-white",
};

const DEFAULT_PROFILE: UserProfile = {
  age: 30,
  sex: "unknown",
  ancestry: "south_asian",
  bmi: null,
  smoking: false,
  alcohol: false,
  exercise_days_per_week: 3,
  diet_type: "balanced",
  family_history: [],
  existing_conditions: [],
};

export default function Home() {
  const [file, setFile] = useState<File | null>(null);
  const [profile, setProfile] = useState<UserProfile>(DEFAULT_PROFILE);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AnalysisResponse | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!file) {
      setError("Please choose a .vcf file first.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const LARGE_FILE_BYTES = 150 * 1024 * 1024;
      const res = file.size > LARGE_FILE_BYTES
        ? await analyzeLargeVcf(file, profile, (progress) => {
            setError(`Reading large VCF locally: ${progress}% complete. The original file is not uploaded.`);
          })
        : await analyzeVcf(file, profile);
      setError(null);
      setResult(res);
    } catch (err: any) {
      setError(err?.response?.data?.detail || err.message || "Analysis failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="max-w-4xl mx-auto px-4 py-10">
      <header className="mb-8">
        <h1 className="text-3xl font-bold text-primary">GeneRisk</h1>
        <p className="text-gray-500 mt-1">
          AI-Powered Genomic Risk Intelligence · Upload a VCF, get an explainable, lifestyle-aware
          disease risk report.
        </p>
      </header>

      {!result && (
        <form onSubmit={handleSubmit} className="bg-white rounded-xl shadow-sm border p-6 space-y-6">
          <div>
            <label className="block font-semibold mb-2">VCF file</label>
            <input
              type="file"
              accept=".vcf,.txt"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              className="block w-full text-sm border rounded-lg p-2"
            />
            <p className="text-xs text-gray-400 mt-1">
              Large VCFs are parsed locally in your browser. Only supported rs-IDs and genotype dosage
              are sent to the backend; the original file is never uploaded.
            </p>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <Field label="Age">
              <input
                type="number"
                value={profile.age}
                onChange={(e) => setProfile({ ...profile, age: Number(e.target.value) })}
                className="input"
              />
            </Field>
            <Field label="Sex">
              <select
                value={profile.sex}
                onChange={(e) => setProfile({ ...profile, sex: e.target.value })}
                className="input"
              >
                <option value="unknown">Prefer not to say</option>
                <option value="male">Male</option>
                <option value="female">Female</option>
              </select>
            </Field>
            <Field label="BMI">
              <input
                type="number"
                step="0.1"
                value={profile.bmi ?? ""}
                onChange={(e) =>
                  setProfile({ ...profile, bmi: e.target.value ? Number(e.target.value) : null })
                }
                className="input"
              />
            </Field>
            <Field label="Exercise days / week">
              <input
                type="number"
                min={0}
                max={7}
                value={profile.exercise_days_per_week}
                onChange={(e) =>
                  setProfile({ ...profile, exercise_days_per_week: Number(e.target.value) })
                }
                className="input"
              />
            </Field>
            <Field label="Diet type">
              <select
                value={profile.diet_type}
                onChange={(e) => setProfile({ ...profile, diet_type: e.target.value })}
                className="input"
              >
                <option value="balanced">Balanced</option>
                <option value="high_sugar">High sugar</option>
                <option value="high_fat">High fat</option>
                <option value="high_salt">High salt</option>
              </select>
            </Field>
            <div className="flex items-center gap-4 pt-6">
              <Checkbox
                label="Smoker"
                checked={profile.smoking}
                onChange={(v) => setProfile({ ...profile, smoking: v })}
              />
              <Checkbox
                label="Drinks alcohol"
                checked={profile.alcohol}
                onChange={(v) => setProfile({ ...profile, alcohol: v })}
              />
            </div>
          </div>

          {error && <p className="text-high text-sm">{error}</p>}

          <button
            type="submit"
            disabled={loading}
            className="w-full bg-primary text-white font-semibold rounded-lg py-3 hover:bg-accent transition disabled:opacity-50"
          >
            {loading ? "Analyzing… (first request may take ~20-40s to wake the API)" : "Analyze my genomic risk"}
          </button>
        </form>
      )}

      {result && (
        <div className="space-y-6">
          <div className="flex items-center justify-between">
            <p className="text-sm text-gray-500">
              Report <span className="font-mono">{result.report_id}</span> · generated in{" "}
              {result.processing_time_sec}s
            </p>
            <div className="flex gap-2">
              {result.pdf_base64 && (
                <button
                  onClick={() => downloadPdf(result.pdf_base64!, `generisk_${result.report_id}.pdf`)}
                  className="text-sm bg-primary text-white px-4 py-2 rounded-lg"
                >
                  Download PDF
                </button>
              )}
              <button
                onClick={() => setResult(null)}
                className="text-sm border px-4 py-2 rounded-lg"
              >
                New analysis
              </button>
            </div>
          </div>

          {Object.entries(result.prs_results).map(([disease, data]: [string, any]) => {
            const fused = result.fused_results[disease] || {};
            const explanation = result.explanations[disease]?.explanation;
            const chart = result.shap_charts[disease];
            return (
              <div key={disease} className="bg-white rounded-xl shadow-sm border p-6">
                <div className="flex items-center justify-between mb-3">
                  <h2 className="text-xl font-semibold text-primary">
                    {disease.replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase())}
                  </h2>
                  <span
                    className={`text-xs font-semibold px-3 py-1 rounded-full ${
                      RISK_COLORS[fused.fused_risk_level] || "bg-gray-300"
                    }`}
                  >
                    {fused.fused_risk_level || data.risk_level} risk
                  </span>
                </div>
                <div className="grid grid-cols-3 gap-4 text-sm mb-4">
                  <Stat label="Risk percentile" value={`${data.risk_percentile}th`} />
                  <Stat label="Genetic-only level" value={data.risk_level} />
                  <Stat label="SNPs found" value={`${data.snps_found}/${data.snps_total}`} />
                </div>
                {chart && <img src={chart} alt={`SHAP chart for ${disease}`} className="rounded-lg border mb-4" />}
                {explanation && (
                  <p className="text-sm text-gray-600 leading-relaxed whitespace-pre-line">{explanation}</p>
                )}
              </div>
            );
          })}

          <p className="text-xs text-gray-400 text-center">
            GeneRisk is an educational/research tool, not a medical diagnosis. Consult a physician
            or genetic counsellor for clinical interpretation.
          </p>
        </div>
      )}

      <style jsx global>{`
        .input {
          width: 100%;
          border: 1px solid #e5e7eb;
          border-radius: 0.5rem;
          padding: 0.5rem 0.75rem;
          font-size: 0.875rem;
        }
      `}</style>
    </main>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="block text-sm font-medium mb-1">{label}</span>
      {children}
    </label>
  );
}

function Checkbox({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="bg-gray-50 rounded-lg p-3 text-center">
      <div className="text-xs text-gray-400">{label}</div>
      <div className="font-semibold text-primary">{value}</div>
    </div>
  );
}
