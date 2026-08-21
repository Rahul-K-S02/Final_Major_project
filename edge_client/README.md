# GeneRisk Edge Filter — for whole-genome VCFs (13-25GB+)

This is the real "edge computing" piece of GeneRisk: a small script that runs
**entirely on your own computer**, no installation beyond Python itself
(3.8+, already on most systems). It never uploads your raw VCF anywhere.

## Why this exists

The browser-upload flow in the main app works fine for consumer genotyping
files (23andMe, MyHeritage, etc — typically 10-50MB). Whole-genome sequencing
VCFs (13-25GB, usually `.vcf.gz`) are a different scale entirely: too big for
a browser upload, a free-tier server's RAM, or reasonable upload time over
home internet. So instead of uploading the giant file, this script does the
filtering *before* anything leaves your machine, then uploads only the tiny
result (usually a few KB to low MB).

## How it works

1. Streams your VCF **line by line** — whether the file is 50MB or 50GB, this
   script never loads more than one line into memory at a time.
2. Reads `.vcf.gz` (bgzipped or regular gzip) transparently — no need to
   `gunzip` it first.
3. Fetches the current list of clinically-scored rs-IDs from the live
   GeneRisk API (`/supported-panel`) so it always matches what the backend
   can actually score. Falls back to a small bundled list if you're offline.
4. Keeps only rows matching that rs-ID panel, and only single-nucleotide
   variants (skips insertions/deletions).
5. For each kept row, extracts **only** the rs-ID, chromosome, position, and
   genotype dosage (0/1/2 copies of the risk allele) — never the actual
   ref/alt sequence letters.
6. Writes that tiny result to a local JSON file you can open and read
   yourself before trusting the tool with `--upload`.
7. If you pass `--upload`, it POSTs just that JSON (typically tens of KB) to
   the GeneRisk API and saves your PDF report locally.

## Usage

```bash
# Dry run — just filter and inspect the output, nothing sent anywhere
python generisk_edge_filter.py my_genome.vcf.gz

# Filter, then upload the tiny filtered result and get your report
python generisk_edge_filter.py my_genome.vcf.gz \
    --profile profile.example.json \
    --api-url https://your-backend.onrender.com \
    --upload
```

Copy `profile.example.json`, edit your age/BMI/lifestyle fields, and pass it
with `--profile`.

## What actually leaves your machine

| Stays on your computer | Sent to the cloud (only with `--upload`) |
|---|---|
| The original 13-25GB `.vcf`/`.vcf.gz` file | A JSON file, typically tens of KB — a list of `{rs_id, chromosome, position, genotype_dosage}` |
| Every non-clinical variant (~99.8% of the file) | Nothing else — no ref/alt letters, no quality scores, no sample metadata |

You can open `filtered_snps.json` in any text editor before running
`--upload` to verify exactly what would be sent.
