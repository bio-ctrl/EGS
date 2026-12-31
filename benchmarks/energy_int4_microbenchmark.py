#!/usr/bin/env python3
"""Deterministic CPU microbenchmark: scalar INT4 reference vs optimized inference."""
from __future__ import annotations
import argparse, json, random, statistics, sys, time
from pathlib import Path
from typing import Sequence

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))
from orcus.quantized_mlp import ENERGY_REFERENCE_LAYERS, ENERGY_REFERENCE_QUANTIZATION, run_int4_mlp_outputs

def scalar_reference(inputs: Sequence[int]) -> tuple[int, ...]:
    current=tuple(inputs)
    for weights,(multiplier,shift) in zip(ENERGY_REFERENCE_LAYERS,ENERGY_REFERENCE_QUANTIZATION):
        activations=[]
        for row in weights:
            accumulator=0
            for weight,value in zip(row,current): accumulator+=weight*value
            product=accumulator*multiplier
            if shift:
                quotient,remainder=divmod(abs(product),1<<shift)
                if remainder*2 >= (1<<shift): quotient+=1
                scaled=-quotient if product<0 else quotient
            else: scaled=product
            activations.append(min(7,max(0,scaled)))
        current=tuple(activations)
    return current

def _measure(callable_,inputs:list[tuple[int,...]],repeats:int)->float:
    durations=[]
    for _ in range(repeats):
        start=time.perf_counter_ns();outputs=[callable_(item) for item in inputs]
        elapsed=time.perf_counter_ns()-start
        if len(outputs)!=len(inputs): raise AssertionError("benchmark lost output rows")
        durations.append(elapsed/1_000_000_000)
    return statistics.median(durations)

def run(sizes:Sequence[int],repeats:int=9,seed:int=20261230)->dict:
    rng=random.Random(seed);results=[]
    for size in sizes:
        vectors=[tuple(rng.randint(-8,7) for _ in range(6)) for _ in range(size)]
        for vector in vectors:
            expected=scalar_reference(vector)
            actual=run_int4_mlp_outputs(ENERGY_REFERENCE_LAYERS,vector,ENERGY_REFERENCE_QUANTIZATION)
            if actual!=expected: raise AssertionError(f"INT4 parity mismatch for input {vector}")
        for vector in vectors[:min(64,len(vectors))]:
            scalar_reference(vector)
            run_int4_mlp_outputs(ENERGY_REFERENCE_LAYERS,vector,ENERGY_REFERENCE_QUANTIZATION)
        baseline_s=_measure(scalar_reference,vectors,repeats)
        optimized_s=_measure(lambda item:run_int4_mlp_outputs(ENERGY_REFERENCE_LAYERS,item,ENERGY_REFERENCE_QUANTIZATION),vectors,repeats)
        results.append({"samples":size,"scalar_reference_seconds_median":round(baseline_s,9),
            "optimized_seconds_median":round(optimized_s,9),"scalar_samples_per_second":round(size/baseline_s,3),
            "optimized_samples_per_second":round(size/optimized_s,3),"speedup":round(baseline_s/optimized_s,4),"bit_exact":True})
    return {"evidence_class":"LOCAL_CPU_MICROBENCHMARK","seed":seed,"repeats":repeats,"results":results,
            "limitations":["Python CPU only","fixed reference workload","no watts/joules measurement","not edge-device timing"]}

def main()->int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes",default="256,4096,16384");parser.add_argument("--repeats",type=int,default=9)
    args=parser.parse_args();sizes=tuple(int(part) for part in args.sizes.split(",") if part.strip())
    if not sizes or any(size<1 for size in sizes) or args.repeats<3: parser.error("sizes must be positive and repeats must be at least 3")
    print(json.dumps(run(sizes,args.repeats),indent=2,sort_keys=True));return 0
if __name__=="__main__":raise SystemExit(main())
