import axios from "axios";

export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export interface UserProfile {
  age: number;
  sex: string;
  ancestry: string;
  bmi: number | null;
  smoking: boolean;
  alcohol: boolean;
  exercise_days_per_week: number;
  diet_type: string;
  family_history: string[];
  existing_conditions: string[];
}

export interface AnalysisResponse {
  report_id: string;
  prs_results: Record<string, any>;
  fused_results: Record<string, any>;
  shap_charts: Record<string, string>;
  explanations: Record<string, any>;
  pdf_base64: string | null;
  processing_time_sec: number;
  timestamp: string;
}

export async function analyzeVcf(file: File, profile: UserProfile): Promise<AnalysisResponse> {
  const form = new FormData();
  form.append("file", file);
  form.append("user_profile", JSON.stringify(profile));

  const res = await axios.post<AnalysisResponse>(`${API_URL}/analyze`, form, {
    headers: { "Content-Type": "multipart/form-data" },
    timeout: 120000,
  });
  return res.data;
}

export async function analyzeLargeVcf(
  file: File,
  profile: UserProfile,
  onProgress?: (progress: number) => void,
): Promise<AnalysisResponse> {
  const panelResponse = await fetch(`${API_URL}/supported-panel`);
  if (!panelResponse.ok) {
    throw new Error("Could not load the supported genetic variant panel.");
  }

  const panel = (await panelResponse.json()) as { rs_ids?: Record<string, unknown> };
  const supportedRsIds = new Set(Object.keys(panel.rs_ids || {}));
  if (!supportedRsIds.size) {
    throw new Error("The backend returned an empty genetic variant panel.");
  }

  if (!file.stream) {
    throw new Error("This browser cannot stream large files. Please use a recent Chrome or Edge.");
  }

  let stream: ReadableStream<Uint8Array> = file.stream();
  if (file.name.toLowerCase().endsWith(".gz")) {
    if (typeof DecompressionStream === "undefined") {
      throw new Error("This browser cannot decompress .vcf.gz files. Please use a recent Chrome or Edge.");
    }
    stream = stream.pipeThrough(new DecompressionStream("gzip"));
  }

  const reader = stream.pipeThrough(new TextDecoderStream()).getReader();
  const filteredSnps: Array<{
    rs_id: string;
    chromosome: string;
    position: number | null;
    genotype_dosage: number;
  }> = [];
  let remainder = "";
  let bytesRead = 0;

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      remainder += value;
      const lines = remainder.split("\n");
      remainder = lines.pop() || "";

      for (const line of lines) {
        if (!line || line.startsWith("#")) continue;
        const columns = line.split("\t");
        if (columns.length < 10) continue;

        const rsId = columns[2].trim();
        if (!supportedRsIds.has(rsId) || columns[3].trim().length !== 1) continue;

        const genotype = columns[9].split(":", 1)[0].replaceAll("|", "/").split("/");
        if (genotype.length !== 2 || genotype.some((allele) => allele === "." || allele === "")) continue;
        const dosage = genotype.reduce((count, allele) => count + (allele !== "0" ? 1 : 0), 0);

        filteredSnps.push({
          rs_id: rsId,
          chromosome: columns[0].trim(),
          position: /^\d+$/.test(columns[1].trim()) ? Number(columns[1]) : null,
          genotype_dosage: dosage,
        });
      }

      bytesRead += new TextEncoder().encode(value).byteLength;
      onProgress?.(Math.min(99, Math.round((bytesRead / file.size) * 100)));
    }
  } finally {
    reader.releaseLock();
  }

  if (remainder && !remainder.startsWith("#")) {
    const columns = remainder.split("\t");
    if (columns.length >= 10 && supportedRsIds.has(columns[2].trim()) && columns[3].trim().length === 1) {
      const genotype = columns[9].split(":", 1)[0].replaceAll("|", "/").split("/");
      if (genotype.length === 2 && !genotype.some((allele) => allele === "." || allele === "")) {
        filteredSnps.push({
          rs_id: columns[2].trim(),
          chromosome: columns[0].trim(),
          position: /^\d+$/.test(columns[1].trim()) ? Number(columns[1]) : null,
          genotype_dosage: genotype.reduce((count, allele) => count + (allele !== "0" ? 1 : 0), 0),
        });
      }
    }
  }

  if (!filteredSnps.length) {
    throw new Error("No supported clinical variants were found in this VCF file.");
  }

  onProgress?.(100);
  const edgeStats = {
    total_variants: null,
    filtered_variants: filteredSnps.length,
    data_sent_to_cloud_mb: Number((JSON.stringify(filteredSnps).length / 1024 / 1024).toFixed(4)),
    source_file_size_gb: Number((file.size / 1024 / 1024 / 1024).toFixed(2)),
    processed_in_browser: true,
  };

  const res = await axios.post<AnalysisResponse>(`${API_URL}/analyze`, {
    filtered_snps: filteredSnps,
    user_profile: profile,
    edge_stats: edgeStats,
  }, { timeout: 120000 });
  return res.data;
}

export function downloadPdf(base64: string, filename: string) {
  const link = document.createElement("a");
  link.href = `data:application/pdf;base64,${base64}`;
  link.download = filename;
  link.click();
}
