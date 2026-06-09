"""
main.py  –  Chạy demo LSM-Tree Simulator
Sử dụng:  python main.py
"""

import time
import random
import json
import os
import shutil

# Cài tự động nếu thiếu thư viện
try:
    from sortedcontainers import SortedDict
except ImportError:
    import subprocess, sys
    subprocess.check_call([sys.executable, "-m", "pip", "install",
                           "sortedcontainers", "matplotlib"])
    from sortedcontainers import SortedDict

import matplotlib.pyplot as plt
import matplotlib.gridspec as gridspec

from lsm_tree import LSMEngine, make_log_entry, SSTABLE_DIR


# ─────────────────────────────────────────────
#  DEMO 1: Ghi liên tục, đo Write Latency
# ─────────────────────────────────────────────
def demo_write_only(engine: LSMEngine, n: int = 80):
    print(f"\n{'─'*55}")
    print(f"  DEMO 1 – Ghi {n} log entries liên tục")
    print(f"{'─'*55}")

    keys_written = []
    for i in range(n):
        entry = make_log_entry(i)
        engine.put(entry)
        keys_written.append(entry["key"])
        time.sleep(0.01)   # mô phỏng tốc độ stream thực tế

    print(f"  ✓ Đã ghi {n} entries xong.")
    return keys_written


# ─────────────────────────────────────────────
#  DEMO 2: Đọc ngẫu nhiên, đo Read Latency
# ─────────────────────────────────────────────
def demo_read(engine: LSMEngine, keys: list, n: int = 30):
    print(f"\n{'─'*55}")
    print(f"  DEMO 2 – Đọc ngẫu nhiên {n} lần")
    print(f"{'─'*55}")

    found = 0
    sample = random.sample(keys, min(n, len(keys)))
    for key in sample:
        result = engine.get(key)
        if result:
            found += 1
            print(f"  GET {key[:30]}... → [{result['level']}] {result['message'][:30]}")
        else:
            print(f"  GET {key[:30]}... → NOT FOUND")

    print(f"\n  ✓ Tìm thấy {found}/{len(sample)} keys")


# ─────────────────────────────────────────────
#  DEMO 3: Quan sát Read Latency tăng theo
#           số SSTable chưa compact
# ─────────────────────────────────────────────
def demo_latency_growth():
    """
    Chạy riêng, tắt compaction, đo read latency tăng dần.
    Minh họa rõ lý do cần compaction.
    """
    print(f"\n{'─'*55}")
    print(f"  DEMO 3 – Read latency tăng khi thêm SSTable")
    print(f"{'─'*55}")

    from lsm_tree import MemTable, SSTable
    import tempfile, os

    tmp_dir   = tempfile.mkdtemp()
    sstables  = []
    all_keys  = []
    results   = []   # (num_sstables, avg_read_ms)

    # Tạo lần lượt 1..6 SSTables
    for batch in range(1, 7):
        items = []
        for i in range(10):
            key = f"{batch:02d}_{i:04d}"
            val = json.dumps({"level": "INFO", "msg": f"batch{batch}_entry{i}"})
            items.append((key, val))
            all_keys.append(key)

        path = os.path.join(tmp_dir, f"sst_{batch:02d}.jsonl")
        sst  = SSTable.write(path, items)
        sstables.append(sst)

        # Đo latency đọc 5 key ngẫu nhiên với số SSTable hiện tại
        latencies = []
        sample    = random.sample(all_keys, min(5, len(all_keys)))
        for key in sample:
            t0 = time.perf_counter()
            for s in reversed(sstables):
                r = s.get(key)
                if r:
                    break
            latencies.append((time.perf_counter() - t0) * 1000)

        avg = round(sum(latencies) / len(latencies), 4)
        results.append((batch, avg))
        print(f"  {batch} SSTable(s) → Read latency TB: {avg} ms")

    shutil.rmtree(tmp_dir)
    return results


# ─────────────────────────────────────────────
#  VẼ ĐỒ THỊ
# ─────────────────────────────────────────────
def plot_metrics(engine: LSMEngine, latency_growth: list):
    fig = plt.figure(figsize=(14, 9))
    fig.patch.set_facecolor("#0f1117")
    gs  = gridspec.GridSpec(2, 2, figure=fig, hspace=0.45, wspace=0.35)

    CYAN   = "#00d4aa"
    ORANGE = "#ff8c42"
    PURPLE = "#a78bfa"
    GRAY   = "#374151"
    TEXT   = "#e5e7eb"

    def style_ax(ax, title, xlabel, ylabel):
        ax.set_facecolor("#1a1d27")
        ax.set_title(title, color=TEXT, fontsize=11, pad=10)
        ax.set_xlabel(xlabel, color="#9ca3af", fontsize=9)
        ax.set_ylabel(ylabel, color="#9ca3af", fontsize=9)
        ax.tick_params(colors="#9ca3af", labelsize=8)
        for spine in ax.spines.values():
            spine.set_edgecolor(GRAY)
        ax.grid(color=GRAY, linewidth=0.4, linestyle="--", alpha=0.6)

    # ── Chart 1: Write Latency theo thời gian ──
    ax1 = fig.add_subplot(gs[0, 0])
    wl  = engine.write_latencies
    ax1.plot(range(len(wl)), wl, color=CYAN, linewidth=1, alpha=0.8)
    ax1.axhline(sum(wl)/len(wl) if wl else 0,
                color=CYAN, linewidth=1, linestyle="--", alpha=0.5,
                label=f"Avg {sum(wl)/len(wl):.3f}ms")
    ax1.legend(fontsize=8, labelcolor=TEXT,
               facecolor="#1a1d27", edgecolor=GRAY)
    style_ax(ax1, "Write Latency theo thời gian", "Số lần ghi", "ms")

    # ── Chart 2: Read Latency theo thời gian ──
    ax2 = fig.add_subplot(gs[0, 1])
    rl  = engine.read_latencies
    ax2.plot(range(len(rl)), rl, color=ORANGE, linewidth=1, alpha=0.8)
    ax2.axhline(sum(rl)/len(rl) if rl else 0,
                color=ORANGE, linewidth=1, linestyle="--", alpha=0.5,
                label=f"Avg {sum(rl)/len(rl):.3f}ms")
    ax2.legend(fontsize=8, labelcolor=TEXT,
               facecolor="#1a1d27", edgecolor=GRAY)
    style_ax(ax2, "Read Latency theo thời gian", "Số lần đọc", "ms")

    # ── Chart 3: Read latency tăng theo số SSTable ──
    ax3 = fig.add_subplot(gs[1, 0])
    xs  = [r[0] for r in latency_growth]
    ys  = [r[1] for r in latency_growth]
    ax3.bar(xs, ys, color=PURPLE, alpha=0.8, width=0.6)
    ax3.plot(xs, ys, color=PURPLE, linewidth=1.5, marker="o",
             markersize=5, alpha=0.9)
    style_ax(ax3, "Read Latency vs Số SSTable (chưa compact)",
             "Số SSTable Level-0", "ms")
    for x, y in zip(xs, ys):
        ax3.text(x, y + 0.0001, f"{y:.4f}", ha="center",
                 color=TEXT, fontsize=7)

    # ── Chart 4: Phân phối mức độ log ──
    ax4 = fig.add_subplot(gs[1, 1])
    # Đọc từ tất cả SSTable
    level_count = {"INFO": 0, "WARNING": 0, "ERROR": 0, "CRITICAL": 0}
    for sst in engine.sstables:
        for _, val_str in sst.read_all():
            try:
                val = json.loads(val_str)
                lvl = val.get("level", "INFO")
                if lvl in level_count:
                    level_count[lvl] += 1
            except Exception:
                pass

    colors = ["#00d4aa", "#facc15", "#f87171", "#f97316"]
    labels = list(level_count.keys())
    sizes  = list(level_count.values())
    if sum(sizes) > 0:
        wedges, texts, autotexts = ax4.pie(
            sizes, labels=labels, colors=colors,
            autopct="%1.0f%%", startangle=140,
            textprops={"color": TEXT, "fontsize": 9}
        )
        for at in autotexts:
            at.set_color("#0f1117")
            at.set_fontsize(8)
    else:
        ax4.text(0.5, 0.5, "Không có dữ liệu\ntrong SSTables",
                 ha="center", va="center", color=TEXT, transform=ax4.transAxes)
    ax4.set_facecolor("#1a1d27")
    ax4.set_title("Phân phối Error Level trong SSTables",
                  color=TEXT, fontsize=11, pad=10)

    fig.suptitle("LSM-Tree Compaction Simulator  –  High-Velocity Logs",
                 color=TEXT, fontsize=13, y=0.98)

    out = "lsm_metrics.png"
    plt.savefig(out, dpi=130, bbox_inches="tight", facecolor=fig.get_facecolor())
    print(f"\n  ✓ Đã lưu biểu đồ → {out}")
    plt.show()


# ─────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────
def main():
    print("=" * 55)
    print("  LSM-TREE COMPACTION SIMULATOR")
    print("  High-Velocity Logs – CSDL Phân tán")
    print("=" * 55)

    # Xóa SSTable cũ từ lần chạy trước
    if os.path.exists(SSTABLE_DIR):
        shutil.rmtree(SSTABLE_DIR)
    os.makedirs(SSTABLE_DIR)

    engine = LSMEngine()

    # Demo 1: Ghi dữ liệu
    keys = demo_write_only(engine, n=80)

    # Chờ compaction nền hoàn tất
    time.sleep(1)

    # Demo 2: Đọc ngẫu nhiên
    demo_read(engine, keys, n=10)

    # Demo 3: Đo latency tăng theo SSTable
    latency_growth = demo_latency_growth()

    # Báo cáo metrics
    engine.report()

    # Vẽ đồ thị
    print("\n  Đang vẽ biểu đồ...")
    plot_metrics(engine, latency_growth)


if __name__ == "__main__":
    main()
