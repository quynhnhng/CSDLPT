"""
LSM-Tree Compaction Simulator - "High-Velocity Logs"
Môn: Cơ sở dữ liệu phân tán
--------------------------------------------------
Mô phỏng: MemTable → SSTable → Compaction
Metric:   Write Latency vs Read Latency
"""

import time
import random
import threading
import json
import os
import heapq
from datetime import datetime
from sortedcontainers import SortedDict   # Skip-list bên dưới

# ─────────────────────────────────────────────
#  CẤU HÌNH TOÀN CỤC
# ─────────────────────────────────────────────
MEMTABLE_MAX_SIZE   = 10          # Flush sau bao nhiêu entry
SSTABLE_DIR         = "sstables"  # Thư mục lưu SSTable
COMPACTION_TRIGGER  = 3           # Compact khi có >= N SSTable ở Level-0

os.makedirs(SSTABLE_DIR, exist_ok=True)

# ─────────────────────────────────────────────
#  LOG ENTRY  (dataset)
# ─────────────────────────────────────────────
ERROR_LEVELS = ["INFO", "WARNING", "ERROR", "CRITICAL"]

def make_log_entry(seq: int) -> dict:
    """Tạo 1 log entry giả lập."""
    return {
        "key":       f"{int(time.time()*1000):016d}_{seq:06d}",  # timestamp_seq
        "timestamp": datetime.now().isoformat(),
        "level":     random.choice(ERROR_LEVELS),
        "message":   random.choice([
            "Connection timeout on node-2",
            "Disk I/O spike detected",
            "Query executed successfully",
            "Replication lag > 500ms",
            "Cache miss ratio: 0.85",
            "Node heartbeat OK",
        ]),
    }


# ──────────────────────────────
#  MEM TABLE  (in-memory, sorted)
# ──────────────────────────────
class MemTable:
    """
    Bảng ghi trong RAM.
    Dùng SortedDict (Skip-list) → O(log n) insert & lookup.
    """

    def __init__(self, max_size: int = MEMTABLE_MAX_SIZE):
        self._data     = SortedDict()   # key → value (JSON string)
        self.max_size  = max_size
        self.lock      = threading.Lock()

    def put(self, key: str, value: dict):
        with self.lock:
            self._data[key] = json.dumps(value)

    def get(self, key: str):
        with self.lock:
            raw = self._data.get(key)
            return json.loads(raw) if raw else None

    def is_full(self) -> bool:
        return len(self._data) >= self.max_size

    def flush_and_clear(self) -> list:
        """Trả về list[(key, value)] đã sort, rồi xóa MemTable."""
        with self.lock:
            items = [(k, v) for k, v in self._data.items()]
            self._data.clear()
            return items

    def __len__(self):
        return len(self._data)


# ─────────────────────────────────────────────
#  SS TABLE  (on-disk, sorted file)
# ─────────────────────────────────────────────
class SSTable:
    """
    File JSON đơn giản, mỗi dòng là 1 entry đã sort theo key.
    Có sparse index để binary-search nhanh hơn.
    """

    def __init__(self, path: str):
        self.path  = path
        self.index = {}   # key → byte offset (sparse index)

    # ── Ghi SSTable ra disk ──
    @classmethod
    def write(cls, path: str, items: list) -> "SSTable":
        """items: list of (key, json_string) đã sort."""
        sst      = cls(path)
        index    = {}
        offset   = 0
        with open(path, "w", encoding="utf-8") as f:
            for i, (key, value) in enumerate(items):
                line = json.dumps({"k": key, "v": value}) + "\n"
                if i % 5 == 0:              # sparse index: cứ 5 entry lưu 1 mốc
                    index[key] = offset
                f.write(line)
                offset += len(line.encode())
        sst.index = index
        return sst

    # ── Đọc toàn bộ SSTable ──
    def read_all(self) -> list:
        items = []
        with open(self.path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:         # bỏ qua dòng trống
                    continue
                obj = json.loads(line)
                items.append((obj["k"], obj["v"]))
        return items

    # ── Tìm 1 key (đọc tuần tự, text mode) ──
    def get(self, target_key: str):
        with open(self.path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if obj["k"] == target_key:
                    return json.loads(obj["v"])
                if obj["k"] > target_key:       # SSTable đã sort theo key.
                                                # Nếu key hiện tại > target_key thì không thể có target phía sau.
                    break
        return None

    def delete(self):
        if os.path.exists(self.path):
            os.remove(self.path)


# ─────────────────────────────────────────────
#  BACKGROUND MERGER  (compaction)
# ─────────────────────────────────────────────
def compact_two_sstables(sst_a: SSTable, sst_b: SSTable, out_path: str) -> SSTable:
    """
    Merge 2 SSTable đã sort bằng min-heap (k-way merge).
    Nếu key trùng → giữ bản mới hơn (sst_b mới hơn sst_a).
    Trả về SSTable mới đã compact.
    """
    items_a = sst_a.read_all()   # [(key, val_json), ...]
    items_b = sst_b.read_all()

    merged   = {}   # key → value_json  (dedup: ghi đè bằng bản mới)
    heap     = []

    # Đẩy tất cả vào heap: (key, source_index, value)
    for key, val in items_a:
        heapq.heappush(heap, (key, 0, val))
    for key, val in items_b:
        heapq.heappush(heap, (key, 1, val))

    while heap:
        key, src, val = heapq.heappop(heap)
        # source 1 (sst_b) mới hơn → ghi đè nếu key đã tồn tại
        if key not in merged or src == 1:   # Nếu key trùng nhau:
                                            # source 1 (sst_b) là SSTable mới hơn nên ưu tiên ghi đè.
            merged[key] = val

    sorted_items = sorted(merged.items())
    return SSTable.write(out_path, sorted_items)


# ─────────────────────────────────────────────
#  LSM ENGINE  (phối hợp tất cả)
# ─────────────────────────────────────────────
class LSMEngine:
    """
    Điều phối MemTable, SSTable list, và Compaction.
    Theo dõi Write/Read latency.
    """

    def __init__(self):
        self.memtable      = MemTable()
        self.sstables      = []          # Level-0 SSTables (chưa compact)
        self.sst_counter   = 0
        self.lock          = threading.Lock()

        # Metrics
        self.write_latencies = []
        self.read_latencies  = []
        self.compaction_log  = []

    # ── WRITE ──
    def put(self, entry: dict):
        t0 = time.perf_counter()

        self.memtable.put(entry["key"], entry)

        if self.memtable.is_full():
            self._flush_memtable()
            if len(self.sstables) >= COMPACTION_TRIGGER:
                # Chạy compaction ở background để không block write operation.
                threading.Thread(
                    target=self._run_compaction, daemon=True
                ).start()

        latency_ms = (time.perf_counter() - t0) * 1000
        self.write_latencies.append(round(latency_ms, 4))

    # ── READ ──
    def get(self, key: str):
        t0 = time.perf_counter()

        # 1. Kiểm tra MemTable trước
        result = self.memtable.get(key)

        # 2. Quét Level-0 SSTables (mới nhất trước)
        if result is None:
            with self.lock:
                sstables_snapshot = list(reversed(self.sstables))
            for sst in sstables_snapshot:
                result = sst.get(key)
                if result:
                    break

        latency_ms = (time.perf_counter() - t0) * 1000
        self.read_latencies.append(round(latency_ms, 4))
        return result

    # ── FLUSH MemTable → SSTable ──
    def _flush_memtable(self):
        items = self.memtable.flush_and_clear()
        if not items:
            return
        path = os.path.join(SSTABLE_DIR, f"sst_{self.sst_counter:04d}.jsonl")
        sst  = SSTable.write(path, items)
        self.sst_counter += 1
        with self.lock:
            self.sstables.append(sst)
        print(f"  [FLUSH] → {os.path.basename(path)}  (total L0: {len(self.sstables)})")

    # ── COMPACTION: gộp 2 SSTable cũ nhất ──
    def _run_compaction(self):
        with self.lock:
            if len(self.sstables) < 2:
                return
            sst_a = self.sstables[0]
            sst_b = self.sstables[1]
            remaining = self.sstables[2:]

        t0 = time.perf_counter()
        out_path = os.path.join(
            SSTABLE_DIR, f"sst_{self.sst_counter:04d}_compact.jsonl"
        )
        merged_sst = compact_two_sstables(sst_a, sst_b, out_path)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        self.sst_counter += 1

        sst_a.delete()
        sst_b.delete()

        with self.lock:
            self.sstables = [merged_sst] + remaining

        msg = (
            f"  [COMPACT] {os.path.basename(sst_a.path)} + "
            f"{os.path.basename(sst_b.path)} → "
            f"{os.path.basename(out_path)}  ({elapsed_ms:.2f}ms)  "
            f"L0 còn: {len(self.sstables)}"
        )
        print(msg)
        self.compaction_log.append(msg)

    # ── Báo cáo metrics ──
    def report(self):
        def avg(lst): return round(sum(lst) / len(lst), 4) if lst else 0
        def mx(lst):  return round(max(lst), 4) if lst else 0

        print("\n" + "="*55)
        print("  METRICS REPORT")
        print("="*55)
        print(f"  Tổng lần ghi      : {len(self.write_latencies)}")
        print(f"  Write latency TB  : {avg(self.write_latencies)} ms")
        print(f"  Write latency MAX : {mx(self.write_latencies)} ms")
        print()
        print(f"  Tổng lần đọc      : {len(self.read_latencies)}")
        print(f"  Read latency TB   : {avg(self.read_latencies)} ms")
        print(f"  Read latency MAX  : {mx(self.read_latencies)} ms")
        print()
        print(f"  SSTables Level-0  : {len(self.sstables)}")
        print(f"  Compaction events : {len(self.compaction_log)}")
        print("="*55)
        return {
            "write_avg": avg(self.write_latencies),
            "write_max": mx(self.write_latencies),
            "read_avg":  avg(self.read_latencies),
            "read_max":  mx(self.read_latencies),
            "sstable_count": len(self.sstables),
        }
