# banking-data-platform: agent notes

Đọc trước khi làm: [docs/RULES.md](docs/RULES.md) (bất biến) > [docs/PRD.md](docs/PRD.md) > [ARCHITECTURE](docs/ARCHITECTURE.md), [DESIGN](docs/DESIGN.md), [KPI_DEFINITIONS](docs/KPI_DEFINITIONS.md), [TASKS](docs/TASKS.md), [PROGRESS](docs/PROGRESS.md).

## Trạng thái (2026-11-12)
- Portfolio cho JD "AI Engineer – định hướng BA Data/DA/DE" (Banking, 70 % Data / 30 % AI). Một repo, 4 module: pipeline (Airflow + dbt + Postgres), analytics/DWH (mart, KPI, Power BI spec, SQL phỏng vấn), DQ & reconciliation (GX + SQL), AI assistant (Text-to-SQL có guard).
- Dữ liệu Berka thật (gitignored, `scripts/download_data.py`). Phần giả lập: tách 3 nguồn, lỗi API, file switch có lỗi cấy (`dq/inject.py`, nhãn ở `landing/switch/_labels.csv`).
- Đã push public: `github.com/luongducthangDS/banking-data-platform` (nhánh `main`); `.env`, `data/`, `landing/` và logs không lên remote.
- Số liệu và việc còn lại: `docs/PROGRESS.md`.

## 2026-12-03 — Power BI CreditRisk cho hồ sơ TPBank DA

- `analytics/powerbi/credit-risk/CreditRisk.pbip` có ba trang phân tích Danh mục, Tín hiệu trước cấp, Ưu tiên rà soát và một trang Đối soát SQL và DAX. Dữ liệu nhúng dùng số khoản và tổng tiền theo nhóm, bao phủ 682 khoản vay. Mô hình gồm một fact, bốn dimension và bảng kịch bản kiểm tra độc lập. Đã kiểm tra 38 file theo schema Microsoft và đối soát SQL từ 1.056.320 giao dịch nguồn.
- Kết quả phân nhóm theo lãi phạt là 26/29 và 50/653. Tỷ lệ 30/575 trong `reports/insights.md` là nhóm không có cả lãi phạt lẫn tín hiệu số dư thấp. Nhóm có lãi phạt khi chỉ lọc khoản đã kết thúc còn 8 khoản; report giữ số đếm, ẩn tỷ lệ nhóm dưới 10.
- Trang rà soát theo dõi 448 khoản còn hiệu lực, 45 khoản loại D. Nhóm có lãi phạt trước cấp ghi nhận 19/21 khoản loại D, so với 26/427 ở nhóm còn lại. Tiền gốc cấp ban đầu của 16 khoản loại D từ 300 nghìn CZK chiếm 55,8% tiền gốc toàn bộ khoản loại D. Tiền gốc theo dữ liệu Berka không biểu thị số dư nợ tại thời điểm chốt.
- Power BI Desktop dùng compatibility level 1606. Đã refresh toàn bộ mô hình, khớp 12/12 kịch bản DAX/SQL và 7/7 lát cắt trang rà soát. Ảnh bốn trang và hai trạng thái lọc ở `analytics/powerbi/credit-risk/screenshots/`. Mở bản PBIP sạch cần refresh mô hình vì gói nguồn không lưu cache. Bản nâng cấp tách vào worktree để giữ chỉnh sửa Power BI có sẵn trong checkout chính.

## Gotchas
- Postgres ở cổng **5433** (máy có Supabase local ở 54322). User ghi `bank`/`bank`; assistant và dq-api dùng `analyst_ro` (chỉ đọc core, marts, dq, recon).
- dbt-core 1.12: test generic phải viết dạng `{accepted_values: {arguments: {values: [...]}}}`.
- Chạy dbt local: `cd warehouse && ../.venv/Scripts/dbt build --profiles-dir .`.
- Thứ tự giao dịch trong cùng ngày không suy ra được từ `trans_id`; số dư lệch ±0,10 CZK ở giao dịch cộng lãi. Mọi kiểm tra số dư phải theo ngày, có dung sai.
- Berka không có đóng tài khoản: churn chỉ là proxy (xem KPI_DEFINITIONS).
- `.env` có `GOOGLE_API_KEY`, `_2`, `_3` copy từ neuro-symbolic-agent; `gemini-3.5-flash` free tier chỉ ~20 request/ngày, model chính là flash-lite.
- Console Windows: chạy script in tiếng Việt với `PYTHONUTF8=1`.
- `.gitattributes` ép LF: `docker/postgres-init.sh` có CRLF sẽ làm container Postgres lỗi khi init.
