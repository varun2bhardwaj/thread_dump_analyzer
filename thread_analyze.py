import os
import re
import sys
from collections import defaultdict, Counter

THREAD_HEADER = re.compile(r'^"([^"]+)"')
STATE = re.compile(r'java.lang.Thread.State:\s+(\w+)')
LOCKED = re.compile(r'- locked <(.+?)>')
WAITING = re.compile(r'- waiting to lock <(.+?)>')
CPU = re.compile(r'cpu=([\d.]+)%')

class ThreadInfo:
    def __init__(self, name):
        self.name = name
        self.state = "UNKNOWN"
        self.cpu = 0.0
        self.locks_held = []
        self.waiting_on = None

class DumpSnapshot:
    def __init__(self, file, threads):
        self.file = file
        self.threads = threads

def parse_dump(path):
    threads = []
    current = None

    with open(path, errors="ignore") as f:
        for line in f:
            line = line.rstrip()
            if line.startswith('"'):
                m = THREAD_HEADER.match(line)
                if m:
                    current = ThreadInfo(m.group(1))
                    cpu = CPU.search(line)
                    if cpu:
                        current.cpu = float(cpu.group(1))
                    threads.append(current)
                continue

            if not current:
                continue

            s = STATE.search(line)
            if s:
                current.state = s.group(1)

            l = LOCKED.search(line)
            if l:
                current.locks_held.append(l.group(1))

            w = WAITING.search(line)
            if w:
                current.waiting_on = w.group(1)

    return threads

# ---------------- ANALYSIS ----------------

def detect_soft_contention(threads):
    blocked = [t for t in threads if t.state == "BLOCKED"]
    ratio = len(blocked) / max(len(threads), 1)
    return ratio, blocked

def detect_thread_pool_exhaustion(threads):
    pools = defaultdict(list)
    for t in threads:
        if "-" in t.name:
            prefix = t.name.split("-")[0]
            pools[prefix].append(t)

    exhausted = {}
    for pool, ts in pools.items():
        runnable = [t for t in ts if t.state == "RUNNABLE"]
        if len(ts) >= 5 and len(runnable) / len(ts) < 0.3:
            exhausted[pool] = len(ts)

    return exhausted

def detect_stuck_threads(snapshots):
    seen = defaultdict(int)
    for snap in snapshots:
        for t in snap.threads:
            seen[t.name] += 1

    return [t for t, c in seen.items() if c == len(snapshots)]

def analyze(snapshots):
    all_threads = [t for s in snapshots for t in s.threads]
    total = len(all_threads)

    findings = []
    score = 0

    # BLOCKED ratio
    blocked_ratio, blocked_threads = detect_soft_contention(all_threads)
    if blocked_ratio > 0.2:
        findings.append(
            f"High lock contention: {blocked_ratio:.0%} threads BLOCKED"
        )
        score += 3

    # Thread pool exhaustion
    exhausted = detect_thread_pool_exhaustion(all_threads)
    if exhausted:
        for pool, size in exhausted.items():
            findings.append(
                f"Thread pool exhaustion suspected: {pool} ({size} threads)"
            )
            score += 2

    # Stuck threads
    stuck = detect_stuck_threads(snapshots)
    if stuck:
        findings.append(
            f"{len(stuck)} threads stuck across all dumps (possible blocking / loop)"
        )
        score += 2

    # CPU imbalance
    cpu_threads = [t for t in all_threads if t.cpu > 50]
    if cpu_threads:
        findings.append(
            f"{len(cpu_threads)} high-CPU threads (>50%) detected"
        )
        score += 1

    return findings, score

# ---------------- OUTPUT ----------------

def header(title):
    print("\n" + "=" * 80)
    print(title)
    print("=" * 80)

def main(dump_dir):
    snapshots = []

    for file in sorted(os.listdir(dump_dir)):
        path = os.path.join(dump_dir, file)
        if os.path.isfile(path):
            threads = parse_dump(path)
            print(f"Parsed {len(threads):4} threads from {file}")
            snapshots.append(DumpSnapshot(file, threads))

    if not snapshots:
        print("No thread dumps found")
        return

    findings, score = analyze(snapshots)

    header("PINPOINT JVM ANALYSIS")

    if not findings:
        print("No critical JVM pathologies detected.")
        print("JVM appears functionally healthy under current heuristics.")
        print("\nRecommendation:")
        print("- Capture dumps during peak load")
        print("- Take 5–7 dumps at 5s intervals")
        print("- Correlate with CPU / GC metrics")
        return

    print("MOST LIKELY JVM PROBLEMS (ranked):\n")
    for i, f in enumerate(findings, 1):
        print(f"{i}. {f}")

    confidence = "LOW"
    if score >= 5:
        confidence = "HIGH"
    elif score >= 3:
        confidence = "MEDIUM"

    header("ASSESSMENT")
    print(f"Confidence level : {confidence}")
    print(f"Severity score   : {score}/8")

    print("\nAction next:")
    print("- Inspect top BLOCKED threads")
    print("- Review synchronized sections")
    print("- Check executor sizes vs load")
    print("- Capture dumps during slowdown")

    print("\nAnalysis complete.\n")

if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python thread_analyzer.py <thread_dump_directory>")
        sys.exit(1)

    main(sys.argv[1])
