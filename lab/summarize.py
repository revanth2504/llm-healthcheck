"""Builds the detection table in the paper from results/faults.jsonl."""
import json,collections
C=["runtime","health","ports","tcp","direct","status","verified","extended"]
rows=[json.loads(l) for l in open("results/faults.jsonl")]
by=collections.defaultdict(list)
for r in rows: by[r["fault"]].append(r)
order=[f for f in dict.fromkeys(r["fault"] for r in sorted(rows,key=lambda r:0))]
order=["stopped","frozen","port_missing","loopback_only","network_detached","gateway_stopped","bad_upstream_name","key_changed","certificate_expired","inference_hangs","wrong_model","wrong_model_same_name","embedding_size","embedding_space","empty_answer","garbled_answer","slow_answer","replica_lost","replica_wrong_model","short_context","none"]
def cell(rs,c):
    k=sum(1 for r in rs if r[c]); n=len(rs)
    return "●" if k==n else ("○" if k==0 else f"{k}/{n}")
print("| Fault | "+" | ".join(C)+" |"); print("|"+"---|"*(len(C)+1))
tot=collections.Counter()
for f in order:
    rs=by[f]; print(f"| {f} | "+" | ".join(cell(rs,c) for c in C)+" |")
    if f!="none":
        for c in C:
            if any(r[c] for r in rs): tot[c]+=1
print("\nfaults detected at least once (of 20):",dict(tot))
print("rounds:",len(rows),"control rounds:",len(by["none"]))
