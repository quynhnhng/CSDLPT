#55 LSM-Tree Compaction Simulator — High-Velocity Logs

> **Môn học:** Cơ sở dữ liệu phân tán  
> **Chủ đề:** #55 — Category 6: NoSQL & Key-Value Stores  
> **Sinh viên:** Nguyễn Nhựt Quỳnh — N23DCCN050

---

##  Mô tả dự án

Dự án mô phỏng cơ chế lưu trữ **LSM-Tree (Log-Structured Merge-Tree)** — kỹ thuật được sử dụng trong các hệ thống CSDL phân tán lớn như Apache Cassandra, LevelDB, RocksDB.

Thay vì cập nhật trực tiếp trên B-Tree (gây random disk write), hệ thống:
1. Nhận log entries liên tục (stream)
2. Ghi vào **MemTable** trên RAM trước
3. Khi đầy thì flush xuống **SSTable** trên disk
4. **Background Merger** tự động gộp các SSTable, xóa key trùng lặp
5. Đo và so sánh **Write Latency vs Read Latency**

---

##  Cấu trúc thư mục

```
DoAnCK/
│
├── lsm_tree.py          # Core engine: MemTable, SSTable, Compaction
├── main.py              # Chạy demo + vẽ biểu đồ
├── sql_logger.py        # Kết nối và lưu dữ liệu vào SQL Server
├── requirements.txt     # Danh sách thư viện cần cài
│
├── sstables/            # Thư mục chứa SSTable files (tự tạo khi chạy)
│   ├── sst_0000.jsonl
│   ├── sst_0001.jsonl
│   └── ...
│
├── lsm_metrics.png      # Biểu đồ 4 charts (tự tạo sau khi chạy main.py)

```

---

## ⚙️ Yêu cầu môi trường

| Phần mềm | Phiên bản tối thiểu |
|---|---|
| Python | 3.8+ |
| SQL Server | 2017+ |
| ODBC Driver | 17 for SQL Server |
| VSCode | Bất kỳ |

---

##  Hướng dẫn cài đặt và chạy

### Bước 1 — Cài thư viện

```bash
pip install -r requirements.txt
```

Gồm 3 thư viện:
- `sortedcontainers` — Skip List cho MemTable
- `matplotlib` — vẽ biểu đồ
- `pyodbc` — kết nối SQL Server

---

### Bước 2 — Cấu hình SQL Server

Mở file `sql_logger.py`, tìm `SQL_CONFIG` và sửa tên server:

```python
SQL_CONFIG = {
    "server":   "TEN_MAY_BAN\\SQLEXPRESS",  # ← sửa chỗ này
    "database": "LSMSimulator",
    "driver":   "ODBC Driver 17 for SQL Server",
    "trusted_connection": "yes",
}
```

Kiểm tra kết nối:

```bash
python sql_logger.py
```

Kết quả mong đợi:
```
[SQL] Database 'LSMSimulator' đã sẵn sàng.
[SQL] Các bảng đã được tạo.
```

---

### Bước 3 — Chạy chương trình chính

```bash
python main.py
```

Quan sát terminal:
```
[FLUSH] → sst_0000.jsonl  (total L0: 1)
[FLUSH] → sst_0001.jsonl  (total L0: 2)
[FLUSH] → sst_0002.jsonl  (total L0: 3)
[COMPACT] sst_0000.jsonl + sst_0001.jsonl → sst_0003_compact.jsonl  (1.74ms)  L0 còn: 2
...
```

Sau khi chạy xong:
- Cửa sổ biểu đồ tự mở (4 charts)
- File `lsm_metrics.png` được lưu vào thư mục hiện tại

---


##  Giải thích từng file

### `lsm_tree.py` — Trái tim của hệ thống

| Class / Hàm | Chức năng |
|---|---|
| `make_log_entry(seq)` | Tạo log entry giả lập (Timestamp, ErrorLevel, Message) |
| `MemTable` | Bộ đệm RAM dùng SortedDict (Skip List) — O(log n) insert/lookup |
| `SSTable` | File .jsonl trên disk, đã sort theo key, có sparse index |
| `compact_two_sstables()` | Gộp 2 SSTable bằng min-heap, giữ key mới nhất — O(N log k) |
| `LSMEngine` | Điều phối toàn bộ: ghi, đọc, flush, compaction, metrics |

**Các hằng số có thể chỉnh:**

```python
MEMTABLE_MAX_SIZE  = 10   # Số entry tối đa trước khi flush
COMPACTION_TRIGGER = 3    # Số SSTable tối đa trước khi compact
SSTABLE_DIR        = "sstables"  # Thư mục lưu SSTable
```

---

### `main.py` — Kịch bản demo

| Hàm | Mô tả |
|---|---|
| `demo_write_only(n=80)` | Ghi n entries liên tục, mỗi entry delay 10ms mô phỏng stream |
| `demo_read(n=10)` | Đọc ngẫu nhiên n keys, in kết quả + đo latency |
| `demo_latency_growth()` | Tạo 1–6 SSTables, đo read latency tăng dần theo số SSTable |
| `plot_metrics()` | Vẽ 4 biểu đồ và lưu file lsm_metrics.png |

---

### `sql_logger.py` — Lưu trữ vào SQL Server

**3 bảng được tạo tự động:**

```
LSMSimulator (database)
├── log_entries         — Mỗi log entry + write latency
├── simulation_runs     — Tổng kết mỗi lần chạy
└── compaction_events   — Lịch sử các lần compaction
```

**Query xem dữ liệu trong SSMS:**

```sql
USE LSMSimulator;

-- Xem log entries
SELECT * FROM log_entries ORDER BY recorded_at DESC;

-- Thống kê theo error level
SELECT error_level, COUNT(*) AS tong, AVG(write_latency) AS avg_ms
FROM log_entries
GROUP BY error_level
ORDER BY tong DESC;

-- Lịch sử chạy simulation
SELECT * FROM simulation_runs ORDER BY run_id DESC;
```

---

##  Ý nghĩa kết quả

### Biểu đồ 1 — Write Latency
Đường **xanh lá** ổn định dưới 1ms → ghi vào RAM luôn nhanh.  
Spike nhỏ = lúc flush MemTable xuống disk.

### Biểu đồ 2 — Read Latency
Đường **cam** dao động nhiều hơn → phải tìm qua nhiều SSTable trên disk.

### Biểu đồ 3 — Read Latency vs Số SSTable 
**Chart quan trọng nhất.** Chứng minh trực quan:

```
1 SSTable  →  ~0.0001 ms
4 SSTables →  ~0.0004 ms
6 SSTables →  ~0.0006 ms
```

Tăng tuyến tính → đây là lý do cần Compaction.

### Biểu đồ 4 — Phân phối Error Level
Tỷ lệ INFO / WARNING / ERROR / CRITICAL xấp xỉ đều nhau (~25% mỗi loại).

---

## 🧪 Thử nghiệm thêm

### Tắt Compaction — quan sát Read Latency tăng
```python
# Trong lsm_tree.py
COMPACTION_TRIGGER = 99
```
Chạy lại `python main.py` → Read Latency tăng liên tục, không giảm.

### Tăng khối lượng ghi
```python
# Trong main.py
keys = demo_write_only(engine, n=500)
```

### Giảm kích thước MemTable — flush thường xuyên hơn
```python
# Trong lsm_tree.py
MEMTABLE_MAX_SIZE = 5
```

---

## 🔗 Lý thuyết liên quan — Özsu & Valduriez

| Quyết định thiết kế | Chương | Nguyên lý |
|---|---|---|
| MemTable ghi RAM trước | Ch. 4 | Sequential I/O nhanh hơn random I/O |
| SSTable = horizontal fragment | Ch. 4 | Horizontal Fragmentation |
| Min-heap merge O(N log k) | Ch. 7 | Sort-merge hiệu quả hơn nested-loop O(N²) |
| Background thread + Lock | Ch. 10 | Concurrency Control |
| W=1, không block write | Ch. 12 | CAP Theorem — chọn AP model |
| JSON value schema-less | Ch. 3 | Heterogeneous distributed DB |

---

##  Xử lý lỗi thường gặp

| Lỗi | Nguyên nhân | Cách sửa |
|---|---|---|
| `ModuleNotFoundError: sortedcontainers` | Chưa cài thư viện | `pip install sortedcontainers` |
| `JSONDecodeError: Expecting value` | Đọc dòng trống trong SSTable | Đã fix trong lsm_tree.py (`.strip()`) |
| `pyodbc login failed (18456)` | Sai user/pass SQL | Dùng Windows Auth hoặc kiểm tra lại `sa` |
| `pyodbc.Error: server not found` | Sai tên server | Sửa `SQL_CONFIG["server"]` đúng tên máy |
| Biểu đồ không hiện | matplotlib cũ | `pip install matplotlib --upgrade` |

---

##  Ghi chú

- Thư mục `sstables/` được xóa và tạo lại mỗi lần chạy `main.py`
- Database `LSMSimulator` trên SQL Server **độc lập** với các database khác — không ảnh hưởng lẫn nhau
- File `lsm_metrics.png`bị ghi đè mỗi lần chạy

---

*LSM-Tree Compaction Simulator — Cơ sở dữ liệu phân tán*
