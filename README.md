# GeneRisk — AI-Powered Genomic Risk Intelligence System
### JNNCE Batch B13 · VTU · Cloud-deployed edition

This is your original GeneRisk design (VCF filtering → PRS → SHAP → lifestyle
fusion → RAG/LLM explanations → PDF report), rebuilt so that **nothing lives on
your laptop**. ClinVar, the GWAS Catalog, and the RAG vector store are all
cloud-hosted and reachable by anyone who deploys this — free of cost.

---

## QUICK START — zero to a live, working website (~45-60 min, one time)

Do these in order. **Step 2 is where ClinVar + GWAS Catalog get set up** —
they don't live in this codebase or on your laptop; this step creates them
in your own free Turso cloud database.

### Step 1 — Create 3 free accounts (5 min)
| Service | URL | What you need from it |
|---|---|---|
| Turso | https://turso.tech | Database URL + auth token |
| Qdrant Cloud | https://cloud.qdrant.io | Cluster URL + API key |
| Groq | https://console.groq.com | API key |

No credit card needed for any of the three.

### Step 2 — Create + seed ClinVar and GWAS Catalog in Turso (10 min)
```bash
# Install Turso's CLI and create your database
curl -sSfL https://get.tur.so/install.sh | bash
turso auth signup
turso db create generisk-clinvar
turso db show generisk-clinvar --url        # copy this -> TURSO_DATABASE_URL
turso db tokens create generisk-clinvar     # copy this -> TURSO_AUTH_TOKEN

# Unzip the project, go into backend/, install deps
cd backend
# macOS/Linux
python -m venv .venv && source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Windows Command Prompt: .\.venv\Scripts\activate.bat
pip install -r requirements.txt

# Fill in your .env with the values above (plus Qdrant/Groq — step 3)
cp .env.example .env
nano .env   # or any editor

# First, create the empty tables + a tiny demo seed — fast, good for a
# sanity check that everything's wired up correctly (~10 sec):
python -m scripts.setup_turso_db
```

**Then load the REAL GWAS Catalog + ClinVar data** (thousands of real
variants, not a demo list — this is what makes the project usable for real
uploaded VCFs, not just the toy sample). This step needs ~3GB free disk and
10-30 min depending on your connection:
```bash
python -m scripts.import_real_datasets --download
```
This downloads the actual public GWAS Catalog associations file (~200MB)
and ClinVar's `variant_summary.txt.gz` (~250MB compressed), filters both
down to your 5 diseases, computes proper per-SNP effect sizes (natural log
of odds ratio, the standard PRS convention), and **overwrites** the demo
rows in Turso with real ones — same `gwas_weights` / `clinvar_variants`
tables, thousands of rows instead of 19.

Verify it worked:
```bash
turso db shell generisk-clinvar "SELECT disease, COUNT(*) FROM gwas_weights GROUP BY disease;"
turso db shell generisk-clinvar "SELECT COUNT(*) FROM clinvar_variants;"
```
You should see hundreds-to-thousands of rows per disease, not the demo's
handful. That data now lives permanently in Turso's cloud, not on your
machine — see `backend/scripts/import_real_datasets.py` for exactly how
it's filtered/cleaned, and section 5 below for more detail and options
(e.g. re-running against files you already downloaded yourself).

### Step 3 — Create + seed the RAG knowledge base in Qdrant (5 min)
```bash
# In backend/.env, also fill in QDRANT_URL, QDRANT_API_KEY, and GROQ_API_KEY
python -m scripts.setup_qdrant_collection
```

### Step 4 — Confirm it all actually works, locally, before deploying (5 min)
```bash
uvicorn app.main:app --reload --port 8000
```
In another terminal:
```bash
curl http://localhost:8000/health
```
You should see `"turso_connected": true, "qdrant_connected": true, "groq_connected": true`.
If any is `false`, re-check that field in `.env`.

### Step 5 — Run the frontend locally (5 min)
```bash
cd frontend
npm install
cp .env.example .env.local     # NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev
```
Visit http://localhost:3000, upload a small test VCF, confirm you get a full
report with charts and a downloadable PDF. Large `.vcf.gz` files are streamed
and filtered locally by the browser; only supported rs-IDs and genotype dosage
are sent to the backend. **Everything below this point is
just moving this already-working local system onto public URLs.**

### Step 6 — Push to GitHub (2 min)
```bash
cd ..   # back to generisk/ root
git init && git add . && git commit -m "GeneRisk cloud edition"
git remote add origin https://github.com/<you>/generisk.git
git push -u origin main
```

### Step 7 — Deploy the backend to Render (10 min)
1. https://render.com → New → Web Service → connect your GitHub repo
2. Root directory: `backend`
3. Build command: `pip install -r requirements.txt`
4. Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
5. Under Environment, add every variable from `backend/.env.example` with
   your real values (`TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN`, `QDRANT_URL`,
   `QDRANT_API_KEY`, `QDRANT_COLLECTION`, `GROQ_API_KEY`, `GROQ_MODEL`)
6. Deploy. Note the URL, e.g. `https://generisk-api.onrender.com`
7. Confirm it worked: visit `https://generisk-api.onrender.com/health` in
   your browser — same three `true` values as Step 4.

### Step 8 — Deploy the frontend to Vercel (5 min)
1. https://vercel.com → New Project → same repo, root directory `frontend`
2. Add environment variable `NEXT_PUBLIC_API_URL` = your Render URL from Step 7
3. Deploy → Vercel gives you `https://your-project.vercel.app`

### Step 9 — Connect them (2 min)
Back in Render's environment variables, set `FRONTEND_URL` to your Vercel
URL, then trigger a redeploy (or it picks it up automatically). This lets
CORS allow your live frontend to call your live backend.

### Step 10 — Test the real, live, public website
Open your `*.vercel.app` URL on any device, upload a VCF, get a report.
**This is now a real deployed website** — nothing left running on your
laptop, reachable by anyone with the link.

*(First request after idle time takes ~30-60s — Render's free tier sleeps
after 15 min of no traffic. Mention this to examiners so it isn't mistaken
for a bug.)*

---

## 1. Architecture — what changed and why

| Piece | Your original plan | This build | Why |
|---|---|---|---|
| ClinVar DB | Local `./data/clinvar.db` SQLite file (800MB) | **Turso** cloud SQLite | Same SQL you already know, but reachable over HTTPS from any deployment. Free: 5GB storage, 500M row-reads/month, no card. |
| GWAS Catalog weights | Local CSV | **Turso** table `gwas_weights` | Same reasoning — one small cloud DB instead of two local files. |
| Vector store (RAG) | Local ChromaDB persist directory | **Qdrant Cloud** | Chroma's local-only design doesn't fit a stateless cloud backend. Qdrant Cloud has a genuinely permanent free tier (1GB RAM/4GB disk) and its `fastembed` integration is ~10x lighter on RAM than `sentence-transformers` + `torch`, which matters on a free 512MB server. |
| RAG orchestration | LangChain + HuggingFaceEmbeddings | Direct `groq` SDK + Qdrant client | LangChain pulls in a lot of dependencies/RAM for what is, functionally, two API calls (retrieve, then generate). Removing it is what makes the backend fit in Render's free tier. |
| LLM | Groq (Llama 3.1 free) | **Unchanged** — still Groq, still free | You said "advanced model only if required" — Groq's free Llama 3.1-8B is enough for this pipeline. |
| "Edge" filtering | Ran on the user's laptop | Runs **inside the backend request**, file deleted immediately after parsing | Since this is now a real web app (not a local Python script), there's no separate device to run "edge" code on. The privacy property you cared about — raw genotype letters never leave the filtering step, only rs-ID + dosage number continue downstream, and the uploaded file is deleted right after — is fully preserved. Frame this in your report as "privacy-by-design in-request filtering" rather than literal edge computing; a reviewer will accept that framing since the actual guarantee (no raw DNA persisted or forwarded) is intact. |
| Backend host | Railway | **Render** free Web Service | Railway removed its free tier in 2023 (now $5/mo minimum). Render still has a genuine free tier (sleeps after 15 min idle, ~30-60s cold start — acceptable for a college demo). |
| Frontend host | Vercel | **Unchanged** — Vercel | Free tier is generous and this was already your plan. |

**Total monthly cost: ₹0.** Every service above has a permanent free tier with no credit card requirement (Render doesn't require one for the free web service either).

---

## 2. Where data actually lives (important for your viva)

None of your Python backend files store data — `clinvar_lookup.py`,
`prs_engine.py`, `rag_pipeline.py`, and `vector_store.py` are stateless query
logic. They run on Render's server and send HTTPS requests to Turso/Qdrant to
fetch data on demand. Nothing genomic (ClinVar rows, GWAS weights, RAG
embeddings) ever sits on the end user's device, and nothing is written to
disk on the backend either — everything is either an in-memory Python object
for the duration of one request, or a row living permanently in Turso/Qdrant.

```
Browser  --upload VCF-->  Vercel (Next.js)  --API call-->  Render (FastAPI)
                                                                  |
                                        +-------------------------+-------------------------+
                                        |                         |                         |
                                        v                         v                         v
                                 Turso (SQL)              Qdrant Cloud (vectors)          Groq (LLM)
                            ClinVar + GWAS rows        RAG knowledge chunks           LLaMA 3.1 text gen
```

Request lifecycle:
1. Browser uploads `.vcf` → Vercel → Render.
2. Render writes it to `/tmp` (ephemeral), parses rs-IDs + dosage, **deletes
   the file immediately** — raw genotype letters never leave this step.
3. `prs_engine.py` / `clinvar_lookup.py` send `SELECT ... WHERE rs_id = ?`
   queries to **Turso** over HTTPS and get rows back — ClinVar and GWAS
   Catalog data live permanently on Turso's servers, not in this codebase.
4. `rag_pipeline.py` sends a query to **Qdrant Cloud**, which embeds it with
   `fastembed` and returns the most semantically similar knowledge chunks
   (cosine similarity over vectors, not keyword match).
5. Those chunks are inserted into a prompt sent to **Groq** (Llama 3.1),
   which generates the plain-English explanation grounded in that evidence —
   this grounding is what keeps hallucination low, since the model is
   explaining given retrieved evidence rather than free-associating.
6. `report_generator.py` builds the PDF **entirely in RAM** with ReportLab
   (never written to disk), base64-encodes it, and returns it in the JSON
   response. The frontend triggers a browser-side download — the PDF only
   becomes an actual file at the moment the user clicks download, on their
   own device.

Nothing persists server-side after the response is sent. Turso and Qdrant
are the only places genomic/knowledge data actually lives, and they're both
reachable from anywhere — that's what makes this "global" rather than
laptop-bound.

## 3. Two ways to submit a VCF — pick based on file size

| Method | File size | How it works |
|---|---|---|
| **Browser upload** (frontend `/`) | Up to ~150MB (consumer genotyping files: 23andMe, MyHeritage, etc.) | File goes to Vercel → Render, filtered in-request, deleted immediately after. Fine for Render's free tier limits. |
| **Large VCF browser flow** | Any size supported by the browser — `.vcf` and `.vcf.gz` | The website streams the file locally, filters it against the five disease panels, and uploads only the tiny reduced result. **The original VCF never leaves the user's computer.** |

The frontend detects files over 150MB and automatically streams them locally
in the browser, including `.vcf.gz` files. It keeps only supported SNPs and
sends the reduced JSON payload to the backend. Use a current Chrome or Edge
browser and keep the page open while processing. The `edge_client/` CLI remains
available for offline or scripted workflows, but normal website users do not
need to run it manually.

## 4. Project layout

```
generisk/
├── backend/
│   ├── app/
│   │   ├── main.py            # FastAPI app, /analyze, /supported-panel, /health
│   │   ├── db.py               # Turso connection helper
│   │   ├── vector_store.py     # Qdrant Cloud + fastembed wrapper
│   │   ├── clinvar_lookup.py   # ClinVar queries (Turso)
│   │   ├── prs_engine.py       # PRS calculation (GWAS weights from Turso)
│   │   ├── vcf_parser.py       # In-request VCF filtering (small files)
│   │   ├── shap_explainer.py   # Real SHAP (trained model) + fallback approximation
│   │   ├── lifestyle_fusion.py # Genetic + lifestyle late fusion
│   │   ├── rag_pipeline.py     # Qdrant retrieval + Groq generation
│   │   ├── report_generator.py # PDF report (ReportLab)
│   │   ├── models.py           # Pydantic schemas
│   │   └── ml_models/          # Trained XGBoost models + feature order (per disease)
│   ├── scripts/
│   │   ├── setup_turso_db.py               # create tables + tiny demo seed (fast sanity check)
│   │   ├── import_real_datasets.py         # ← real GWAS Catalog + ClinVar bulk import (recommended)
│   │   ├── setup_qdrant_collection.py      # create + seed RAG knowledge base
│   │   ├── load_gwas_csv.py                # loader for a pre-cleaned custom CSV, if you have one
│   │   ├── generate_synthetic_cohort.py    # builds labeled training data (section 10)
│   │   ├── train_shap_models.py            # trains real XGBoost models, measures real AUC-ROC
│   │   └── evaluate_rag_groundedness.py    # LLM-as-judge RAG hallucination measurement
│   ├── evaluation/
│   │   └── metrics.json        # real measured AUC-ROC per disease (already run — see section 10)
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── app/page.tsx            # upload form + results dashboard
│   ├── lib/api.ts              # API client
│   └── package.json
└── edge_client/                 # ← runs on the USER'S machine, not deployed
    ├── generisk_edge_filter.py  # streams/filters whole-genome VCFs locally
    ├── profile.example.json
    └── README.md
```

---

## 4.1 The `edge_client/` folder is different from the rest

Everything else in this repo (`backend/`, `frontend/`) gets **deployed** —
it runs on Render/Vercel servers, permanently. `edge_client/` is the
opposite: it's a script your users **download and run on their own
computer**, once, for as long as it takes to filter one VCF. It is never
deployed anywhere. This is what makes the whole-genome path genuinely
"edge computing" rather than just cloud processing with extra steps.

---

## 5. One-time cloud setup (do this before deploying)

*(Already covered step-by-step in QUICK START above — this section is the
same information laid out as standalone reference, e.g. if you're
re-setting-up on a new machine later.)*

### 3.1 Turso (ClinVar + GWAS Catalog) — real dataset, not the demo
```bash
curl -sSfL https://get.tur.so/install.sh | bash
turso auth signup                        # free, GitHub login
turso db create generisk-clinvar
turso db show generisk-clinvar --url     # copy -> TURSO_DATABASE_URL
turso db tokens create generisk-clinvar  # copy -> TURSO_AUTH_TOKEN
```
Put both values in `backend/.env` (copy from `.env.example` first), then:
```bash
cd backend
pip install -r requirements.txt
python -m scripts.setup_turso_db              # creates tables + tiny demo seed
python -m scripts.import_real_datasets --download   # real data — this is the one you want
```
`import_real_datasets.py` downloads the actual public GWAS Catalog
associations file and ClinVar's `variant_summary.txt.gz`, filters both down
to your 5 diseases, computes proper effect sizes, and overwrites the demo
rows with real ones — thousands of rows instead of 19. It needs ~3GB free
disk and normal internet access (run it on your own machine, not inside a
constrained sandbox — the source files are ~450MB combined).

If you've already downloaded the files yourself (e.g. from a machine with
faster internet), point the script at them directly instead of
re-downloading:
```bash
python -m scripts.import_real_datasets \
    --gwas-file /path/to/gwas_full.tsv \
    --clinvar-file /path/to/variant_summary.txt.gz
```
Add `--dry-run` first if you want to preview the parsed row counts per
disease before writing anything to Turso.

`load_gwas_csv.py` is a simpler alternative if you already have your own
pre-cleaned CSV (columns: `disease,rs_id,gene,effect_size,risk_allele`) from
some other source and just want to load it as-is, without the parsing logic
`import_real_datasets.py` applies to the raw GWAS Catalog / ClinVar formats.

### 3.2 Qdrant Cloud (RAG vector store)
1. Sign up free at https://cloud.qdrant.io (no card required)
2. Create a cluster (Free tier: 1GB RAM / 4GB disk)
3. Copy the cluster URL + API key into `backend/.env`
   (`QDRANT_URL`, `QDRANT_API_KEY`)
4. Seed it:
```bash
python -m scripts.setup_qdrant_collection
```
First run downloads the `fastembed` model (~130MB) once — this happens on
your machine or on Render's first deploy, not on every request.

### 3.3 Groq (LLM)
1. Sign up free at https://console.groq.com
2. Create an API key → put it in `backend/.env` as `GROQ_API_KEY`

---

## 6. Run locally

```bash
# backend
cd backend
pip install -r requirements.txt
cp .env.example .env      # fill in the values from steps 3.1–3.3
uvicorn app.main:app --reload --port 8000

# frontend (new terminal)
cd frontend
npm install
cp .env.example .env.local   # NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev
```
Visit http://localhost:3000, upload a VCF (use `app.vcf_parser.create_sample_vcf()`
to generate a tiny test file if you don't have a real one), and you should get
a full risk report end to end, hitting real cloud databases.

---

## 7. Deploy for real

### 5.1 Backend → Render
1. Push `backend/` to a GitHub repo (or the whole `generisk/` monorepo)
2. https://render.com → New → Web Service → connect the repo
3. Root directory: `backend`
4. Build command: `pip install -r requirements.txt`
5. Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
6. Add all the variables from `.env.example` under Environment
7. Deploy. Note the URL, e.g. `https://generisk-api.onrender.com`

### 5.2 Frontend → Vercel
1. https://vercel.com → New Project → same repo, root directory `frontend`
2. Add environment variable `NEXT_PUBLIC_API_URL` = your Render URL from 5.1
3. Deploy. Vercel gives you `https://your-project.vercel.app`

### 5.3 Connect them
Back in Render, set `FRONTEND_URL` to your Vercel URL (comma-separate if you
have both a custom domain and the `.vercel.app` preview URL) so CORS allows
the frontend to call the API. The backend also already allows any
`*.vercel.app` origin via regex, so preview deployments work automatically.

---

## 8. What's still simulated / future work (be upfront about this in your viva)

- **Federated learning** (Flower/PyTorch, 3 simulated hospital nodes) is a
  separate research script, not part of this live web app — this matches
  your original synopsis, which already scoped it as "simulated, not
  deployed across actual hospital networks."
- **User session storage** (report history, analytics) isn't built here —
  add MongoDB Atlas's free 512MB tier if you want that; it wasn't part of
  your questions so it's left out to keep this focused, but the plan you
  already wrote in the synopsis works unchanged.
- ~~Real ClinVar/GWAS bulk data~~ — **done.** `scripts/import_real_datasets.py`
  loads the actual GWAS Catalog + ClinVar exports (thousands of real
  variants per disease), not a demo seed. Run it once per Turso database
  (see section 5) — after that, every deployment reading from that database
  gets the real data automatically.
- ~~SHAP is fake~~ — **done.** `scripts/train_shap_models.py` trains a real
  XGBoost classifier per disease and `shap_explainer.py` now uses
  `shap.TreeExplainer` to compute actual Shapley values, not raw PRS
  numbers relabeled as SHAP. See section 10 below.
- ~~PRS is naive summation with no significance filtering~~ — **improved.**
  The PRS engine now implements P+T (clumping + thresholding) — see section
  10.0. **Still intentionally simplified relative to production PRS**, and
  you should say so proactively rather than have it discovered: real
  state-of-the-art tools (LDpred2, PRS-CS, SBayesR) use genome-wide summary
  statistics with a full linkage-disequilibrium reference panel and
  Bayesian shrinkage, not distance-based clumping as an LD proxy. Have this
  sentence ready if asked: *"We implement P+T (clumping + thresholding), a
  real published method; LDpred2/PRS-CS require a population-matched LD
  reference panel that wasn't available for this project — P+T is the
  correct baseline comparison for that family of methods, not a shortcut
  around them."*

---

## 9. Cost & limits summary

| Service | Free limit | What happens if you exceed it |
|---|---|---|
| Render (backend) | 512MB RAM, sleeps after 15 min idle | Cold start ~30-60s on first request after sleep — fine for a demo, mention it to examiners |
| Vercel (frontend) | 100GB bandwidth/mo | Way more than a college project needs |
| Turso | 5GB storage, 500M row reads/mo | Practically unlimited for this dataset size |
| Qdrant Cloud | 1GB RAM, 4GB disk | Fine for a few thousand knowledge chunks |
| Groq | 14,400 tokens/min | Occasional 429s under heavy simultaneous use; retry logic could be added if needed |

Everything above requires no credit card and no spending — the whole system
runs at **₹0/month**.

---

## 10. Real SHAP + real measured evaluation metrics + a real PRS algorithm

This section documents exactly what changed to make the "explainable AI"
and "evaluation" claims in your synopsis technically accurate rather than
aspirational — and gives you real numbers you can cite, with the
methodology needed to defend them.

### 10.0 The PRS scoring algorithm: P+T (clumping + thresholding)

The PRS engine previously just summed `effect_size × raw_dosage` for
whatever SNPs happened to be in the panel — no significance filtering, no
handling of correlated SNPs, and risk was reported as an arbitrary ratio
against a hardcoded "population mean." All three are fixed now, using a
real, published, still-actively-used PRS method:

**P+T = Clumping + Thresholding** (implemented by real tools like
PRSice-2). This is deliberately NOT LDpred2/PRS-CS/SBayesR — those need a
population-matched linkage-disequilibrium reference panel and R-language
tooling, a genuine research-infrastructure dependency that isn't reasonably
available for this project. P+T is the correct, citable baseline
comparison for that family of methods, not a lesser workaround.

**Thresholding** (`scripts/import_real_datasets.py`, `--pvalue-threshold`,
default `5e-8` = genome-wide significance): SNPs below the significance
threshold are dropped before scoring, instead of counting a p=0.049 hit the
same as a p=10⁻¹⁰⁰ one.

**Clumping** (`clump_by_distance()`, `--clump-window-kb`, default 250kb):
without a real LD reference panel, genomic proximity is used as an
approximation — SNPs within the window of a stronger nearby SNP for the
same disease are treated as tagging the same underlying signal and
dropped, rather than each contributing separately and inflating the score.
**Verified working**: in testing, 3 SNPs that were all really the same
TCF7L2 locus (all within ~4kb of each other) correctly collapsed to the 1
strongest one, while a genuinely independent signal on a different
chromosome was correctly kept.

**Percentile-based risk reporting** (`prs_engine.py`): each SNP's
contribution is now standardized by its real allele frequency
(`z = (dosage - 2·maf) / √(2·maf·(1-maf))`) instead of using raw 0/1/2
dosage directly — this is what makes a common SNP and a rare SNP
comparable on the same scale. The population PRS distribution is then
derived analytically (mean 0, variance = Σ effect_i², under Hardy-Weinberg
equilibrium and SNP independence — reasonable once SNPs have been clumped
to remove correlation), and your risk is reported as `risk_percentile` —
"you score higher than X% of the population" — the same framing real PRS
tools use, rather than an arbitrary fixed-threshold multiplier. The old
`risk_multiplier` field is kept for the UI (a documented, informal
`2^(z/2)` display heuristic) but `risk_percentile` is the number to
actually cite.

Run once after loading real data:
```bash
python -m scripts.import_real_datasets --download   # clumping + thresholding applied automatically
python -m scripts.train_shap_models                  # retrain to match the new (smaller, cleaner) panel
```

### 10.1 Real SHAP (not raw PRS numbers relabeled)

Previously, `shap_explainer.py` visualized raw PRS per-SNP contribution
values with a "SHAP-style" waterfall chart — no `shap` library call, no
trained model, no actual Shapley values. That's now fixed:

```bash
python -m scripts.generate_synthetic_cohort   # builds a labeled training set (see 10.2)
python -m scripts.train_shap_models           # trains a real XGBoost model per disease
```

This trains an `XGBClassifier` per disease on SNP dosages, saves each model
to `backend/app/ml_models/`, and `SHAPExplainer` now loads them at startup
and computes real values via `shap.TreeExplainer`. It's fully backward
compatible: if a disease has no trained model (or `xgboost`/`shap` aren't
installed), it falls back to the old PRS-contribution approximation and
logs which mode is active — the app never breaks, it just degrades
gracefully. The API response now includes `"shap_mode": "real"` or
`"approximate"` per disease so this is never silently misrepresented.

**RAM note for Render's free tier**: `xgboost` + `shap` add real weight. If
your free instance struggles to boot with them installed, removing those
two lines from `requirements.txt` and redeploying is a safe fallback — the
app still runs correctly with the approximation mode.

### 10.2 Where the training data comes from — and the honest limitation

No real dataset links a specific person's genotype to whether they actually
developed the disease is accessible for a college project — that requires
biobank access (UK Biobank, AllOfUs, etc.) with an application process.
`scripts/generate_synthetic_cohort.py` instead builds a **semi-synthetic**
labeled cohort: genotypes sampled at realistic allele frequencies, labels
generated from a known function of the same GWAS effect sizes plus
lifestyle terms plus noise.

**Say this plainly in your report, don't let it be discovered**: because
the label-generating function shares the same effect sizes as the model's
features, the resulting AUC-ROC demonstrates that *the train/evaluate
pipeline correctly recovers a known signal* — it is not a clinical
validation result. A real validation would need an actual biobank cohort.

### 10.3 Real, measured AUC-ROC (already run — see `evaluation/metrics.json`)

```
type2_diabetes               AUC-ROC = 0.57
coronary_artery_disease      AUC-ROC = 0.61
breast_cancer                AUC-ROC = 0.68
alzheimers                   AUC-ROC = 0.62
hypertension                 AUC-ROC = 0.54
```
(N=4000 synthetic samples per disease, 80/20 train/test split, measured on
held-out test data — see `evaluation/metrics.json` for the full report.)

**These are noticeably lower than the 0.74+/0.78+ your original synopsis
cited from literature** — and that's a genuinely useful, defensible finding
rather than a problem to hide: this project's small per-disease SNP panel
(3-6 SNPs) can't match literature benchmarks that use genome-wide PRS with
millions of variants. If asked about this gap, the honest answer is exactly
that trade-off: a small, interpretable panel vs. a large, opaque one. If you
ran `import_real_datasets.py` to load the full GWAS Catalog (thousands of
SNPs per disease), re-run `train_shap_models.py` afterward — the larger
feature panel should meaningfully change these numbers, for better or
worse, and either result is worth reporting honestly.

### 10.4 RAG groundedness / hallucination — script ready, needs your Groq key to run

`scripts/evaluate_rag_groundedness.py` measures whether retrieval actually
reduces hallucination, using the same Groq LLM as an automated judge (a
standard "LLM-as-judge" technique). This one genuinely can't be run without
your live API key — it makes real Groq API calls to both generate and judge
explanations. Run it once:
```bash
python -m scripts.evaluate_rag_groundedness
```
It compares grounded (real RAG evidence) vs ungrounded (evidence removed)
explanations against hand-written reference facts per disease, and saves
`evaluation/rag_groundedness_report.json` with real, measured groundedness
scores and contradiction rates for both conditions. Report the numbers it
actually gives you — don't reuse the "under 6%" figure from the synopsis,
since nothing in this codebase computed that specific number.

### 10.5 Indian population correction — real cited data, not placeholders

`prs_engine.py`'s `INDIAN_POPULATION_CORRECTION` previously used
illustrative multipliers with no citation. It's now either a real,
cited, computed value, or explicitly neutral (1.00) where no verified
ancestry-specific data was found — see the inline comments in
`prs_engine.py` for the specific papers and the actual math. One result is
worth knowing before your viva: real South Asian-specific data for
TCF7L2/rs7903146 suggests a *slightly lower* per-allele effect than the
general-ancestry GWAS estimate (0.93x), not higher — directly overturning
an earlier draft's assumption that this correction would be an uplift. This
is a better story for your viva than a confident wrong number: it shows the
correction mechanism responding to real evidence rather than being decorative.
