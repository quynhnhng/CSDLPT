"""
sql_logger.py  –  Lưu metrics từ LSM Engine vào SQL Server
Môn: Cơ sở dữ liệu phân tán

Yêu cầu: pyodbc  (pip install pyodbc)
Cấu hình: chỉnh SQL_CONFIG bên dưới cho khớp với SQL Server của bạn.
"""

import json
import time
import pyodbc
from datetime import datetime

# ─────────────────────────────────────────────
#  ⚙ CẤU HÌNH SQL SERVER  ← SỬA Ở ĐÂY
# ─────────────────────────────────────────────
SQL_CONFIG = {
    "server":   "LAPTOP-0MTQ2SCJ\\MSSQLSERVER01",          # tên server hoặc IP
    "database": "LSMSimulator",       # tên database (sẽ tự tạo bảng)
    "driver":   "ODBC Driver 17 for SQL Server",
    # Chọn 1 trong 2 cách xác thực:
    # Cách A – Windows Authentication (không cần user/password):
    "trusted_connection": "yes",
    # Cách B – SQL Authentication (bỏ comment 2 dòng dưới, comment Cách A):
    # "uid": "sa",
    # "pwd": "123",
}


# ─────────────────────────────────────────────
#  KẾT NỐI
# ─────────────────────────────────────────────
def get_connection():
    cfg = SQL_CONFIG
    if cfg.get("trusted_connection") == "yes":
        conn_str = (
            f"DRIVER={{{cfg['driver']}}};"
            f"SERVER={cfg['server']};"
            f"DATABASE={cfg['database']};"
            f"Trusted_Connection=yes;"
        )
    else:
        conn_str = (
            f"DRIVER={{{cfg['driver']}}};"
            f"SERVER={cfg['server']};"
            f"DATABASE={cfg['database']};"
            f"UID={cfg['uid']};PWD={cfg['pwd']};"
        )
    return pyodbc.connect(conn_str, timeout=5)


# ─────────────────────────────────────────────
#  TẠO BẢNG (nếu chưa có)
# ─────────────────────────────────────────────
CREATE_TABLES_SQL = """
-- Bảng 1: Lưu từng log entry được ghi vào LSM
IF NOT EXISTS (
    SELECT * FROM sysobjects
    WHERE name='log_entries' AND xtype='U'
)
CREATE TABLE log_entries (
    id            INT IDENTITY(1,1) PRIMARY KEY,
    entry_key     NVARCHAR(50)   NOT NULL,
    log_timestamp NVARCHAR(30)   NOT NULL,
    error_level   NVARCHAR(10)   NOT NULL,
    message       NVARCHAR(255)  NOT NULL,
    write_latency FLOAT,                        -- ms
    recorded_at   DATETIME2 DEFAULT GETDATE()
);

-- Bảng 2: Lưu kết quả mỗi lần chạy simulation
IF NOT EXISTS (
    SELECT * FROM sysobjects
    WHERE name='simulation_runs' AND xtype='U'
)
CREATE TABLE simulation_runs (
    run_id           INT IDENTITY(1,1) PRIMARY KEY,
    run_time         DATETIME2 DEFAULT GETDATE(),
    total_writes     INT,
    total_reads      INT,
    write_avg_ms     FLOAT,
    write_max_ms     FLOAT,
    read_avg_ms      FLOAT,
    read_max_ms      FLOAT,
    sstable_count    INT,
    compaction_count INT,
    notes            NVARCHAR(500)
);

-- Bảng 3: Log từng lần compaction
IF NOT EXISTS (
    SELECT * FROM sysobjects
    WHERE name='compaction_events' AND xtype='U'
)
CREATE TABLE compaction_events (
    event_id        INT IDENTITY(1,1) PRIMARY KEY,
    event_time      DATETIME2 DEFAULT GETDATE(),
    sst_merged_a    NVARCHAR(100),
    sst_merged_b    NVARCHAR(100),
    sst_output      NVARCHAR(100),
    duration_ms     FLOAT,
    entries_before  INT,
    entries_after   INT
);
"""


def setup_database():
    """Tạo database và các bảng cần thiết."""
    try:
        # Kết nối vào master để tạo database nếu chưa có
        cfg = SQL_CONFIG
        if cfg.get("trusted_connection") == "yes":
            master_str = (
                f"DRIVER={{{cfg['driver']}}};"
                f"SERVER={cfg['server']};"
                f"DATABASE=master;"
                f"Trusted_Connection=yes;"
            )
        else:
            master_str = (
                f"DRIVER={{{cfg['driver']}}};"
                f"SERVER={cfg['server']};"
                f"DATABASE=master;"
                f"UID={cfg['uid']};PWD={cfg['pwd']};"
            )

        conn = pyodbc.connect(master_str, timeout=5, autocommit=True)
        cur  = conn.cursor()

        db = cfg["database"]
        cur.execute(f"""
            IF NOT EXISTS (
                SELECT name FROM sys.databases WHERE name = '{db}'
            )
            CREATE DATABASE [{db}]
        """)
        conn.close()
        print(f"  [SQL] Database '{db}' đã sẵn sàng.")

        # Kết nối vào database mới tạo, tạo bảng
        conn = get_connection()
        cur  = conn.cursor()
        for stmt in CREATE_TABLES_SQL.split(";"):
            stmt = stmt.strip()
            if stmt:
                cur.execute(stmt)
        conn.commit()
        conn.close()
        print("  [SQL] Các bảng đã được tạo.")
        return True

    except Exception as e:
        print(f"  [SQL] Không thể kết nối SQL Server: {e}")
        print("  → Tiếp tục chạy mà không lưu vào SQL.")
        return False


# ─────────────────────────────────────────────
#  GHI DỮ LIỆU
# ─────────────────────────────────────────────
def insert_log_entry(conn, entry: dict, write_latency_ms: float):
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO log_entries
            (entry_key, log_timestamp, error_level, message, write_latency)
        VALUES (?, ?, ?, ?, ?)
    """,
        entry["key"],
        entry["timestamp"],
        entry["level"],
        entry["message"],
        write_latency_ms,
    )
    conn.commit()


def insert_simulation_run(conn, metrics: dict, notes: str = ""):
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO simulation_runs
            (total_writes, total_reads, write_avg_ms, write_max_ms,
             read_avg_ms, read_max_ms, sstable_count, compaction_count, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """,
        metrics.get("total_writes", 0),
        metrics.get("total_reads",  0),
        metrics.get("write_avg",    0),
        metrics.get("write_max",    0),
        metrics.get("read_avg",     0),
        metrics.get("read_max",     0),
        metrics.get("sstable_count", 0),
        metrics.get("compaction_count", 0),
        notes,
    )
    conn.commit()


# ─────────────────────────────────────────────
#  TRUY VẤN / BÁO CÁO
# ─────────────────────────────────────────────
def print_sql_report(conn):
    cur = conn.cursor()
    print("\n  ── SQL Server Report ──────────────────────")

    # Thống kê theo error level
    cur.execute("""
        SELECT error_level,
               COUNT(*)        AS total,
               AVG(write_latency) AS avg_write_ms
        FROM log_entries
        GROUP BY error_level
        ORDER BY total DESC
    """)
    print("\n  [Thống kê theo Error Level]")
    print(f"  {'Level':<10} {'Tổng':>8} {'Avg Write(ms)':>15}")
    print("  " + "-"*36)
    for row in cur.fetchall():
        print(f"  {row[0]:<10} {row[1]:>8} {row[2]:>15.4f}")

    # Lần chạy gần nhất
    cur.execute("""
        SELECT TOP 1 *
        FROM simulation_runs
        ORDER BY run_id DESC
    """)
    row = cur.fetchone()
    if row:
        print(f"\n  [Lần chạy gần nhất – ID {row[0]}]")
        print(f"  Thời gian  : {row[1]}")
        print(f"  Writes     : {row[2]}  |  Reads: {row[3]}")
        print(f"  Write avg  : {row[4]:.4f} ms  max: {row[5]:.4f} ms")
        print(f"  Read avg   : {row[6]:.4f} ms  max: {row[7]:.4f} ms")
        print(f"  SSTables   : {row[8]}  |  Compactions: {row[9]}")


# ─────────────────────────────────────────────
#  MAIN TÍCH HỢP  (dùng kết hợp với main.py)
# ─────────────────────────────────────────────
if __name__ == "__main__":
    print("Kiểm tra kết nối SQL Server...")
    ok = setup_database()

    if ok:
        conn = get_connection()

        # Ví dụ: chèn 1 entry thử nghiệm
        from lsm_tree import make_log_entry
        entry = make_log_entry(0)
        insert_log_entry(conn, entry, write_latency_ms=0.42)
        print("  [SQL] Đã chèn 1 entry thử nghiệm.")

        # Ví dụ: chèn kết quả simulation giả
        insert_simulation_run(conn, {
            "total_writes": 80, "total_reads": 10,
            "write_avg": 0.15,  "write_max": 2.1,
            "read_avg":  0.35,  "read_max":  3.2,
            "sstable_count": 4, "compaction_count": 3,
        }, notes="Test run")

        print_sql_report(conn)
        conn.close()
    else:
        print("Chạy không có SQL – chỉ dùng file local.")
