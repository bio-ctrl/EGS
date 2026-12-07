#!/usr/bin/env python3
"""Evidence-gated matched-workload FPGA benchmark harness.

Matrix: M5.3, M6, M8 × sequence 10, 64, 256. Requires explicit raw receipts.
Only LIVE_RUNTIME receipts produce throughput; comparisons require identical
workload IDs and input hashes. Simulated cycles and synthesis clocks are never
converted into application throughput.
"""
from __future__ import annotations
import argparse,hashlib,json
from pathlib import Path
WORKLOADS={f"{m}:seq{s}" for m in ("M5.3","M6","M8") for s in (10,64,256)}
CLASSES={"SIMULATION","SYNTHESIS","IMPLEMENTATION","LIVE_RUNTIME"}
def sha256(p):
 h=hashlib.sha256()
 with p.open("rb") as f:
  for b in iter(lambda:f.read(1<<20),b""):h.update(b)
 return h.hexdigest()
def validate(r):
 required=("platform","device","toolchain","source_commit","workload_id","input_sha256","raw_log_sha256","evidence_class")
 missing=[k for k in required if not r.get(k)]
 if missing: raise ValueError("missing receipt fields: "+", ".join(missing))
 if r["workload_id"] not in WORKLOADS: raise ValueError(f"unsupported workload {r['workload_id']}")
 if r["evidence_class"] not in CLASSES: raise ValueError(f"unsupported evidence class {r['evidence_class']}")
 out=dict(r);out["tokens_per_second"]=None;out["milliseconds_per_token"]=None
 if r["evidence_class"]=="LIVE_RUNTIME":
  elapsed=r.get("elapsed_seconds");tokens=r.get("tokens_completed")
  if not isinstance(elapsed,(int,float)) or elapsed<=0:raise ValueError("LIVE_RUNTIME needs positive measured elapsed_seconds")
  if not isinstance(tokens,int) or tokens<=0:raise ValueError("LIVE_RUNTIME needs positive tokens_completed")
  out["tokens_per_second"]=tokens/elapsed;out["milliseconds_per_token"]=1000*elapsed/tokens
 return out
def compare(rows):
 live=[r for r in rows if r["evidence_class"]=="LIVE_RUNTIME"];out=[]
 for i,a in enumerate(live):
  for b in live[i+1:]:
   if a["workload_id"]==b["workload_id"] and a["input_sha256"]==b["input_sha256"]:
    out.append({"workload_id":a["workload_id"],"platform_a":a["platform"],"platform_b":b["platform"],
     "tokens_per_second_a":a["tokens_per_second"],"tokens_per_second_b":b["tokens_per_second"],
     "ratio_a_over_b":a["tokens_per_second"]/b["tokens_per_second"],"basis":"MATCHED_LIVE_RUNTIME_AND_INPUT_HASH"})
 return out
def main():
 p=argparse.ArgumentParser();p.add_argument("receipts",nargs="+",type=Path);p.add_argument("--output",type=Path,default=Path("build/fpga_benchmark/report.json"));a=p.parse_args()
 rows=[]
 for path in a.receipts:
  raw=json.loads(path.read_text(encoding="utf-8"))
  rows.extend(validate(x) for x in (raw if isinstance(raw,list) else [raw]))
 received={r["workload_id"] for r in rows}
 report={"required_workloads":sorted(WORKLOADS),"received_workloads":sorted(received),
  "missing_workloads":sorted(WORKLOADS-received),"receipts":rows,"matched_live_runtime_comparisons":compare(rows),
  "source_files":[{"path":str(p),"sha256":sha256(p)} for p in a.receipts],
  "evidence_boundary":"Missing results remain missing; only matched LIVE_RUNTIME receipts support throughput comparison."}
 a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n",encoding="utf-8")
 print(json.dumps({k:report[k] for k in ("received_workloads","missing_workloads","matched_live_runtime_comparisons")},indent=2));return 0
if __name__=="__main__":raise SystemExit(main())
