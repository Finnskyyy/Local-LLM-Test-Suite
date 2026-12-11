"""Versioned public evaluation splits, downloaded once on first use."""
import json
from pathlib import Path
from huggingface_hub import hf_hub_download

ROOT = Path(__file__).resolve().parent
SOURCES = {
    "coding": ("livecodebench/code_generation_lite", "0fe84c3912ea0c4d4a78037083943e8f0c4dd505", ["test6.jsonl"]),
    "swe": ("princeton-nlp/SWE-bench_Lite_bm25_13K", "8d4bee9605fd8d72f14373a7f64d070c92f575c8", ["data/test-00000-of-00001.parquet"]),
    "contracts": ("nguha/legalbench", "daec8237410aa23e3faf4bc41ad8b3a7e1696826", []),
    "docs": ("zai-org/LongBench", "5e628be450b7e67fb7ae6e201bd6d8f7056f7672", ["data.zip"]),
    "compare": ("hotpotqa/hotpot_qa", "1908d6afbbead072334abe2965f91bd2709910ab", ["distractor/validation-00000-of-00001.parquet"]),
    "ifeval": ("google/IFEval", "966cd89545d6b6acfd7638bc708b98261ca58e84", ["ifeval_input_data.jsonl"]),
    "mmlu": ("TIGER-Lab/MMLU-Pro", "b189ec765aa7ed75c8acfea42df31fdae71f97be", ["data/test-00000-of-00001.parquet"]),
    "search": ("mteb/LegalQuAD", "63d19df8936de92ea3583207354233d92f065604", ["corpus.jsonl", "queries.jsonl", "qrels/test.jsonl"]),
}


def source(key, name=None):
    repo, revision, files = SOURCES[key]
    return Path(hf_hub_download(repo, name or files[0], repo_type="dataset", revision=revision,
                                cache_dir=str(ROOT / ".cache" / "hub")))


def jsonlines(path):
    with path.open(encoding="utf-8") as file:
        for line in file:
            if line.strip():
                yield json.loads(line)


if __name__ == "__main__":
    for key, (_, _, files) in SOURCES.items():
        for name in files:
            print(source(key, name), flush=True)

