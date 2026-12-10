# Deep Research V3 — Bản đồ codebase

> Hướng dẫn đặt code theo [kiến trúc Modular Monolith][architecture]. [schemas.md](schemas.md) mô tả bảng, DTO và trạng thái nghiệp vụ tương ứng.

## 1. Trạng thái checkout khi soạn tài liệu

| Đường dẫn | Nội dung kiểm tra được |
|---|---|
| [compose.yaml](compose.yaml) | Định nghĩa PostgreSQL 17, database `deep_research`, cổng host mặc định `5433` và volume dữ liệu. |
| [backend/pyproject.toml](backend/pyproject.toml) | Khai báo Python >= 3.11, FastAPI, Uvicorn, SQLAlchemy, Psycopg và Alembic. |
| [backend/uv.lock](backend/uv.lock) và [backend/.python-version](backend/.python-version) | Lockfile của uv và mốc Python 3.11 dùng khi phát triển. |
| `backend/app/` | Thư mục đang trống tại thời điểm kiểm tra. App entry point, các module, migration, workflow và test bên dưới là cấu trúc dự kiến. |

Kiểm chứng kết nối DB, migration và health endpoint là điều kiện hoàn thành Phase 0.

## 2. Cây thư mục dự kiến

```text
deep-research-v3/
├── compose.yaml
├── architecture (1).md
├── schemas.md
├── codebase.md
└── backend/
    ├── pyproject.toml
    ├── uv.lock
    ├── .env.example
    ├── alembic.ini
    ├── alembic/
    │   ├── env.py
    │   └── versions/
    ├── app/
    │   ├── __init__.py
    │   ├── main.py
    │   ├── core/
    │   │   ├── config.py
    │   │   ├── exceptions.py
    │   │   ├── logging.py
    │   │   └── security.py
    │   ├── db/
    │   │   ├── base.py
    │   │   └── session.py
    │   ├── shared/
    │   │   ├── llm.py
    │   │   ├── events.py
    │   │   └── types.py
    │   ├── api/v1/router.py
    │   ├── modules/
    │   │   ├── runs/
    │   │   ├── planning/
    │   │   ├── search/
    │   │   ├── screening/
    │   │   ├── reading/
    │   │   ├── gap_check/
    │   │   ├── approval/
    │   │   ├── synthesis/
    │   │   ├── report/
    │   │   └── study_design/
    │   └── workflow/
    │       ├── graph.py
    │       ├── state.py
    │       ├── nodes.py
    │       └── transitions.py
    └── tests/
        ├── unit/
        ├── integration/
        └── e2e/
```

`main.py` lắp ráp ứng dụng và đăng ký router tổng. `core/config.py` đọc cấu hình môi trường, gồm `DATABASE_URL`. `core/exceptions.py` giữ lỗi dùng chung tại lớp ứng dụng và tích hợp xử lý lỗi tại API. `core/security.py` xác thực danh tính cho lớp API, còn service kiểm tra quyền trên tài nguyên. `core/logging.py` cấu hình log và loại dữ liệu nhạy cảm.

`db/base.py` chứa `DeclarativeBase`. `db/session.py` tạo engine và quản lý vòng đời session. `alembic/env.py` nạp model đã có, dùng metadata chung và đọc URL kết nối từ môi trường. `shared/` dành cho hợp đồng có nhiều nơi sử dụng, ví dụ `LLMPort`.

## 3. Trách nhiệm từng file trong module

| File | Trách nhiệm |
|---|---|
| `domain.py` | Entity, value object, trạng thái và quy tắc nghiệp vụ thuần Python. |
| `service.py` | Thực hiện use case, kiểm tra quyền và trạng thái hiện hành, điều phối ports và transaction qua dependency. Công khai input/output cho bên gọi. |
| `ports.py` | Protocol cho repository, provider hoặc capability bên ngoài mà service cần. |
| `exceptions.py` | Lỗi nghiệp vụ đặc thù của module, ví dụ xung đột plan version. |
| `models.py` | Bảng SQLAlchemy, quan hệ và ràng buộc persistence. |
| `repository.py` | Thực hiện persistence port, ánh xạ ORM với domain và DTO. Commit thuộc service hoặc unit of work. |
| `schemas.py` | DTO HTTP cho request và response. Xem [hợp đồng API](schemas.md#4-http-dto-đề-xuất). |
| `router.py` | Endpoint, validate dữ liệu, lấy danh tính, gọi service và map kết quả/lỗi HTTP. |
| `dependencies.py` | Lắp repository, service và adapter cho entry point của module. |
| `adapters/` | Hiện thực port gọi provider, với timeout, xác thực API, parse response và ánh xạ lỗi. |

Tạo file khi có trách nhiệm cụ thể. Module nội bộ có thể chỉ cần domain, service và ports. Ví dụ `search/adapters/pubmed.py` thực hiện `SearchSourcePort`, còn chuẩn hóa và quy tắc dedup thuộc module Search.

## 4. Bản đồ module và điểm bắt đầu đọc

| Module | Đọc trước | Trách nhiệm |
|---|---|---|
| Runs | `runs/domain.py`, `runs/service.py` | Tạo, đọc, hủy run, kiểm tra transition và ghi lịch sử. |
| Planning | `planning/service.py` | Tạo plan có phạm vi, tiêu chí, queries và nguồn, quản lý version để trình A1. |
| Approval | `approval/service.py`, `approval/domain.py` | Tạo snapshot/request, nhận quyết định của reviewer và kiểm tra snapshot hiện hành. |
| Search | `search/service.py`, `search/ports.py` | Tìm theo plan đã duyệt, theo dõi attempt, hợp nhất định danh và lưu provenance. |
| Screening | `screening/service.py` | Áp tiêu chí đã duyệt và lưu quyết định cùng lý do. |
| Reading | `reading/service.py`, `reading/ports.py` | Lấy full text và trích dẫn bằng chứng có locator, version/hash và trạng thái verification. |
| Gap Check | `gap_check/domain.py`, `gap_check/service.py` | Kiểm coverage, mâu thuẫn, phạm vi và budget trước khi chọn bước kế tiếp. |
| Synthesis | `synthesis/service.py` | Tạo findings từ snapshot đã qua A2 và kiểm từng claim thực nghiệm có evidence hỗ trợ. |
| Report | `report/service.py` | Xuất draft hoặc reviewed với references và limitations. |
| Study Design | `study_design/` khi mở rộng | Đề xuất protocol từ khoảng trống nghiên cứu. Module nằm ngoài đường găng MVP. |

Các đường dẫn trong bảng là điểm vào dự kiến dưới `backend/app/modules/`. Module gọi public service hoặc contract của module khác. Domain chỉ phụ thuộc quy tắc và kiểu dữ liệu nghiệp vụ. API, SQLAlchemy, LangGraph và SDK provider nằm ở lớp tích hợp.

## 5. Luồng gọi và ranh giới transaction

1. **Tạo run.** Router tổng đăng ký endpoint Runs. Router module validate DTO và chuyển caller cùng câu hỏi vào service. Service tạo run và event qua persistence port trong cùng transaction, rồi trả DTO để API tạo response.
2. **Duyệt A1.** Planning lưu một plan version. Approval tạo snapshot và request tương ứng. Khi reviewer gửi quyết định, Approval kiểm quyền và snapshot hiện hành. Search chỉ chạy sau khi plan version đó đã qua A1.
3. **Thu thập và đọc.** Workflow gọi Search, Screening, Reading rồi Gap Check. Khi cần gọi provider, service đóng transaction trước khi I/O. Sau I/O, service mở transaction ghi kết quả và kiểm lại run version để loại kết quả đã lỗi thời.
4. **Xử lý khoảng trống.** Khi còn budget và phạm vi giữ nguyên, quay lại Search. Khi cần sửa phạm vi, tạo plan version mới và quay lại A1. Khi thiếu bằng chứng và hết budget, chuyển sang nhánh báo cáo draft.
5. **Duyệt A2 và xuất báo cáo.** Approval kiểm snapshot evidence. Synthesis chỉ dùng evidence từ snapshot đã qua A2. Report ghi references, limitations và trạng thái tương ứng.

`workflow/graph.py` nối nodes và checkpoint. `nodes.py` chuyển ID/DTO cho các service. `transitions.py` chọn cạnh dựa trên kết quả use case, ví dụ quay lại Search theo kết quả Gap Check. `state.py` khai báo trạng thái thực thi tối thiểu. Khi resume, node tải lại business state từ PostgreSQL. Đọc run, danh sách plan và báo cáo có thể đi từ API thẳng vào service.

## 6. Trình tự triển khai và kiểm thử

| Phase | Code triển khai | Điều kiện kiểm tra |
|---|---|---|
| 0 · Foundation | Config, DB session, Alembic, health endpoint, cấu hình pytest | Health endpoint chạy, kết nối PostgreSQL được, chạy migration trên database kiểm thử. |
| 1 · Runs, Planning, A1 | Domain/service trước, rồi repository, migration, router và test | Tạo run, tạo plan version, duyệt đúng snapshot. Search bị chặn khi chưa qua A1. |
| 2 · Search, Screening | Fake search port, một adapter thật, normalize/dedup, screening | Phân biệt timeout, lỗi tất cả nguồn và kết quả rỗng. Truy xuất được nguồn phát hiện bài. |
| 3 · Reading, Gap Check, A2 | Full text, evidence locator, coverage, budget, approval snapshot | Thiếu full text được ghi nhận. Request lỗi thời không được duyệt. |
| 4 · Synthesis, Report | Claim-to-evidence, references, limitations, draft/reviewed | Claim thực nghiệm truy ra evidence. Nhánh hết budget có draft với giới hạn rõ ràng. |
| 5 · Workflow | LangGraph nodes, conditional edges, interrupt/resume, CLI/test runner | Chạy được happy path, partial path, hủy và resume. |
| 6 · Runtime | Cơ chế job bền vững, retry/idempotency, outbox khi cần, quan sát tiến trình | Restart/retry giữ được trạng thái và tránh kết quả trùng. API start chỉ trả 202 khi tiếp nhận job đáng tin cậy. |

Đặt test quy tắc domain và use case với fake port trong `tests/unit/`, test repository/migration/provider adapter trong `tests/integration/`, và test luồng A1 đến Report trong `tests/e2e/`. Kiểm thử shape DTO và mapping lỗi ở lớp biên. Đánh giá precision/recall sàng lọc, locator và hỗ trợ claim bằng bộ dữ liệu đánh giá riêng.

Từ thư mục gốc có thể kiểm tra và khởi động cấu hình DB đã có bằng `docker compose config --quiet` và `docker compose up -d --wait postgres`. Sau khi tạo app entry point và Alembic, chạy từ `backend/` bằng `uv run uvicorn app.main:app --reload` và `uv run alembic upgrade head` với `DATABASE_URL` đã cấu hình. Các lệnh app và migration là điểm vào dự kiến của Phase 0.

[architecture]: architecture%20%281%29.md
