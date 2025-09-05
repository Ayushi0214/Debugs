"""
Stratified, deterministic 500k sample from a large CSV.

- Strata column: 'Store ID'  (change STRATA_COL as needed)
- Stable key: ['Invoice ID', 'Line'] (change KEY_COLS if needed)
- Deterministic selection: keep the rows with the smallest CRC32 hash per stratum
- Allocation: proportional to stratum size using Largest Remainder (Hamilton) method
"""

import csv
import math
import zlib
from collections import defaultdict
import heapq
from pathlib import Path

# ====== CONFIG ======
IN_PATH  = "sales.csv"                 # input CSV
OUT_PATH = "sales_sampled_500k.csv"    # output CSV
TARGET_TOTAL = 500_000                 # total rows desired
STRATA_COL = "Store ID"                # stratification column (e.g., 'Store ID', 'Customer', 'Payment M')
KEY_COLS = ["Invoice ID", "Line"]      # stable key columns that uniquely identify a row
ENCODING = "utf-8"                     # change if needed
# ====================

def stable_hash_from_row(row, key_cols):
    # Deterministic 32-bit unsigned hash of selected key columns
    key = "|".join(str(row.get(c, "")) for c in key_cols)
    return zlib.crc32(key.encode("utf-8")) & 0xFFFFFFFF

def pass1_count_strata(path, strata_col):
    counts = defaultdict(int)
    total = 0
    with open(path, newline="", encoding=ENCODING) as f:
        r = csv.DictReader(f)
        for row in r:
            counts[row.get(strata_col, "")] += 1
            total += 1
    return counts, total

def allocate_targets(counts, total, target_total):
    """
    Proportional allocation so sum(targets) == target_total exactly.
    Uses Largest Remainder method.
    """
    # initial quotas
    quotas = {g: (count / total) * target_total for g, count in counts.items()}
    floors = {g: int(math.floor(q)) for g, q in quotas.items()}
    assigned = sum(floors.values())
    remain = target_total - assigned

    # distribute remaining units by largest fractional remainder
    remainders = sorted(
        ((g, quotas[g] - floors[g]) for g in counts.keys()),
        key=lambda x: x[1],
        reverse=True
    )
    targets = floors.copy()
    for i in range(remain):
        g, _ = remainders[i]
        targets[g] += 1
    return targets

def stratified_deterministic_sample(in_path, out_path, strata_col, key_cols, target_total):
    # 1) Count rows per stratum
    counts, total = pass1_count_strata(in_path, strata_col)
    if total == 0:
        raise ValueError("Input CSV appears empty or has no data rows.")

    # 2) Compute per-stratum targets summing to target_total
    targets = allocate_targets(counts, total, target_total)

    # 3) One pass: keep the rows with the smallest hashes per stratum
    # Max-heap (store negative hash) of fixed size per stratum:
    #   heaps[g] holds up to targets[g] items of (-hash, idx, row)
    heaps = {}
    # monotonically increasing index (for tie-breaking in heap)
    idx = 0

    with open(in_path, newline="", encoding=ENCODING) as f:
        r = csv.DictReader(f)
        fieldnames = r.fieldnames or []
        # Ensure all referenced columns exist
        missing = [c for c in [strata_col] + key_cols if c not in fieldnames]
        if missing:
            raise ValueError(f"Missing expected column(s) in CSV: {missing}")

        # Initialize heaps only for strata we saw in pass1 (saves memory)
        for g, k in targets.items():
            if k > 0:
                heaps[g] = []  # max-heap via negative hash

        for row in r:
            g = row.get(strata_col, "")
            k = targets.get(g, 0)
            if k <= 0:
                continue  # this stratum gets no rows in the sample

            h = stable_hash_from_row(row, key_cols)
            entry = (-h, idx, row)   # negative => max-heap
            idx += 1

            heap = heaps[g]
            if len(heap) < k:
                heapq.heappush(heap, entry)
            else:
                # If this row's hash is smaller than the current largest kept item, replace it
                if entry > heap[0]:  # because entries are negative hash; "greater" means "smaller actual hash"
                    heapq.heapreplace(heap, entry)

    # 4) Collect rows from all heaps and write to CSV
    # Flatten and sort by (stratum, actual hash) just for neatness (optional)
    selected_rows = []
    for g, heap in heaps.items():
        for neg_h, _, row in heap:
            selected_rows.append((g, -neg_h, row))

    # Optional sort to make output stable
    selected_rows.sort(key=lambda t: (t[0], t[1]))

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding=ENCODING) as fout:
        if not selected_rows:
            # If no rows selected (e.g., very small file), still write header
            with open(in_path, newline="", encoding=ENCODING) as f:
                r = csv.DictReader(f)
                writer = csv.DictWriter(fout, fieldnames=r.fieldnames or [])
                writer.writeheader()
            return

        fieldnames = list(selected_rows[0][2].keys())
        writer = csv.DictWriter(fout, fieldnames=fieldnames)
        writer.writeheader()
        for _, _, row in selected_rows:
            writer.writerow(row)

    print(f"Done. Wrote {len(selected_rows):,} rows to {out_path}")

if __name__ == "__main__":
    stratified_deterministic_sample(
        IN_PATH,
        OUT_PATH,
        STRATA_COL,
        KEY_COLS,
        TARGET_TOTAL
    )
