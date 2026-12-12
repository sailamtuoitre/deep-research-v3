# Deep Research V3 — Bản đồ codebase

> Hướng dẫn đặt code theo [kiến trúc Modular Monolith][architecture]. [schemas.md](schemas.md) mô tả bảng, DTO và trạng thái nghiệp vụ tương ứng. Vị trí code và hợp đồng bàn giao của agent được mô tả ở mục 4.3.

## 1. Trạng thái checkout khi soạn tài liệu

| Đường dẫn | Nội dung kiểm tra được |
|---|---|
| [compose.yaml](../compose.yaml) | Định nghĩa PostgreSQL 17, database `deep_research`, cổng host mặc định `5433` và volume dữ liệu. |
| [backend/pyproject.toml](../backend/pyproject.toml) | Khai báo Python >= 3.11, FastAPI, Uvicorn, SQLAlchemy, Psycopg và Alembic. |
| [backend/uv.lock](../backend/uv.lock) và [backend/.python-version](../backend/.python-version) | Lockfile của uv và mốc Python 3.11 dùng khi phát triển. |
| [backend/alembic.ini](../backend/alembic.ini) | Trỏ đến `backend/app/alembic/`, nơi đặt `env.py`, template revision và các revision trong `versions/`. |
| `backend/app/db/` | Đã có `base.py` và `session.py`. Cấu hình session và tích hợp migration thuộc Phase 0. |
| `backend/app/module_planning/` | Tạo plan phiên bản đầu và liệt kê các phiên bản plan của run. |
| `backend/app/module_Approval/` | Quản lý yêu cầu A1 cho plan và A2 cho snapshot evidence, ghi quyết định và kiểm tra yêu cầu còn hiện hành. |
| [`backend/app/api/v1/router.py`](../backend/app/api/v1/router.py) | Đăng ký các router Runs, Planning, Approval, Search, Screening, Reading, Gap Check, Synthesis và Report. |
| Multi-agent và workflow | Ba `agent.py`, `shared/llm.py` và `backend/app/workflow/` là các phần dự kiến bổ sung. |

Kiểm chứng kết nối DB, migration và health endpoint là điều kiện hoàn thành Phase 0.

## 2. Cây thư mục dự kiến

Cây này kết hợp mã nguồn hiện có với cấu trúc đích. Các mục ghi **dự kiến** trong cây đánh dấu phần tích hợp multi-agent và module Study Design.

```text
deep-research-v3/
├── compose.yaml
├── docs/
│   ├── architecture (1).md
│   ├── codebase.md
│   ├── implement-agent..md
│   └── schemas.md
└── backend/
    ├── README.md
    ├── .python-version
    ├── pyproject.toml
    ├── uv.lock
    ├── .env.example
    ├── alembic.ini
    ├── app/
    │   ├── __init__.py
    │   ├── main.py
    │   ├── alembic/
    │   │   ├── env.py
    │   │   ├── script.py.mako
    │   │   └── versions/
    │   ├── core/
    │   │   ├── config.py
    │   │   ├── exceptions.py
    │   │   ├── logging.py
    │   │   └── security.py
    │   ├── db/
    │   │   ├── base.py
    │   │   └── session.py
    │   ├── shared/
    │   │   ├── llm.py                # dự kiến
    │   │   ├── events.py
    │   │   └── types.py
    │   ├── api/v1/router.py
    │   ├── module_runs/
    │   ├── module_planning/
    │   │   └── agent.py              # dự kiến
    │   ├── module_search/
    │   ├── module_screening/
    │   │   └── agent.py              # dự kiến
    │   ├── module_Reading/
    │   │   └── agent.py              # dự kiến
    │   ├── module_Gap_Check/
    │   ├── module_Approval/
    │   ├── module_synthesis/
    │   ├── module_report/
    │   ├── module_study_design/     # dự kiến
    │   └── workflow/               # dự kiến
    │       ├── graph.py
    │       ├── state.py
    │       ├── nodes.py
    │       ├── transitions.py
    │       └── cli.py
    └── tests/
        ├── unit/
        ├── integration/
        └── e2e/
```

`main.py` lắp ráp ứng dụng và đăng ký router tổng. `core/config.py` đọc cấu hình môi trường, gồm `DATABASE_URL`. `core/exceptions.py` giữ lỗi dùng chung tại lớp ứng dụng và tích hợp xử lý lỗi tại API. `core/security.py` xác thực danh tính cho lớp API, còn service kiểm tra quyền trên tài nguyên. `core/logging.py` cấu hình log và loại dữ liệu nhạy cảm.

`backend/app/alembic/` là thư mục migration riêng, ngang hàng với `db/` và các package nghiệp vụ. Theo thiết kế, `alembic/env.py` nạp ORM model vào metadata chung và đọc URL kết nối từ môi trường.

`db/base.py` cung cấp declarative base. Theo thiết kế, `db/session.py` tạo engine và quản lý vòng đời session. `shared/` dành cho hợp đồng có nhiều nơi sử dụng, ví dụ `LLMPort`.

## 3. Trách nhiệm từng file trong module

| File | Trách nhiệm |
|---|---|
| `domain.py` | Entity, value object, trạng thái và quy tắc nghiệp vụ thuần Python. |
| `service.py` | Thực hiện use case, kiểm tra quyền và trạng thái hiện hành, điều phối ports và transaction qua dependency. Công khai input/output cho bên gọi. |
| `ports.py` | Protocol cho repository, provider hoặc capability bên ngoài mà service cần. |
| `agent.py` (dự kiến) | Contract, prompt và kiểm tra cấu trúc đề xuất của agent trong module. |
| `exceptions.py` | Lỗi nghiệp vụ đặc thù của module, ví dụ xung đột plan version. |
| `models.py` | Bảng SQLAlchemy, quan hệ và ràng buộc persistence. |
| `repository.py` | Thực hiện persistence port, ánh xạ ORM với domain và DTO. Commit thuộc service hoặc unit of work. |
| `schemas.py` | DTO HTTP cho request và response. Xem [hợp đồng API](schemas.md#4-http-dto-đề-xuất). |
| `router.py` | Endpoint, validate dữ liệu, lấy danh tính, gọi service và map kết quả/lỗi HTTP. |
| `dependencies.py` | Lắp repository, service và adapter cho entry point của module. |
| `adapters/` | Hiện thực port gọi provider, với timeout, xác thực API, parse response và ánh xạ lỗi. |

Tạo file khi có trách nhiệm cụ thể. Module nội bộ có thể chỉ cần domain, service và ports. Ví dụ `module_search/adapters/europe_pmc.py` thực hiện `SearchSourcePort`, còn chuẩn hóa và quy tắc dedup thuộc module Search.

## 4. Bản đồ module và điểm bắt đầu đọc

| Module | Đọc trước | Trách nhiệm |
|---|---|---|
| Runs | `module_runs/domain.py`, `module_runs/service.py` | Tạo, đọc run và ghi chuyển tiếp hiện có. Use case hủy run đang thực thi thuộc kế hoạch workflow. |
| Search | `module_search/service.py`, `module_search/ports.py` | Tìm theo plan đã duyệt, theo dõi attempt, hợp nhất định danh và lưu provenance. |
| Screening | `module_screening/service.py` | Áp tiêu chí đã duyệt và lưu quyết định cùng lý do. |
| Reading | `module_Reading/service.py`, `module_Reading/ports.py` | Lấy full text và trích dẫn bằng chứng có locator, version/hash và trạng thái verification. |
| Gap Check | `module_Gap_Check/domain.py`, `module_Gap_Check/service.py` | Kiểm coverage, mâu thuẫn, phạm vi và budget trước khi chọn bước kế tiếp. |
| Synthesis | `module_synthesis/service.py` | Tạo findings từ snapshot đã qua A2 và kiểm từng claim thực nghiệm có evidence hỗ trợ. |
| Report | `module_report/service.py` | Xuất draft hoặc reviewed với references và limitations. |
| Study Design | `module_study_design/` khi mở rộng | Đề xuất protocol từ khoảng trống nghiên cứu. Module nằm ngoài đường găng MVP. |

Các đường dẫn trong bảng nằm dưới `backend/app/`. Theo cấu trúc đích, module gọi public service hoặc contract của module khác. Domain chỉ phụ thuộc quy tắc và kiểu dữ liệu nghiệp vụ. API, SQLAlchemy, LangGraph và SDK provider nằm ở lớp tích hợp.

### 4.1. Planning — `module_planning/`

Planning sở hữu nội dung plan và phiên bản plan của từng run. Code hiện có tạo plan phiên bản đầu từ câu hỏi nghiên cứu và đọc các phiên bản đã lưu. Tạo phiên bản mới khi cần đổi phạm vi là bước dự kiến ở mục 5.

| File | Trách nhiệm |
|---|---|
| [`service.py`](../backend/app/module_planning/service.py) | Tạo nội dung plan, tạo plan ban đầu và liệt kê plan của run. |
| `domain.py`, `models.py`, `repository.py` | Định nghĩa `Plan`, lưu vào `research_plans` và truy vấn phiên bản hiện hành qua `find_current_plan`. |
| `router.py`, `schemas.py` | Cung cấp API tạo và liệt kê plan cùng DTO `PlanResponse`. |

### 4.2. Approval — `module_Approval/`

Approval sở hữu snapshot, yêu cầu duyệt và quyết định của reviewer. Với A1, service hiện đọc phiên bản plan hiện hành qua `module_planning.repository.find_current_plan` và dùng `PlanResponse` để tạo dữ liệu snapshot. Khi nhận quyết định, service kiểm tra yêu cầu còn ứng với plan hiện hành. A2 hiện tạo snapshot bằng chứng từ Gap Check và các quyết định screening tương ứng qua [`evidence.py`](../backend/app/module_Approval/evidence.py).

| File | Trách nhiệm |
|---|---|
| [`service.py`](../backend/app/module_Approval/service.py) | Tạo và liệt kê yêu cầu A1, kiểm tra tính hiện hành và ghi quyết định. |
| `domain.py` | Định nghĩa quyết định, lỗi xung đột và hàm băm nội dung snapshot. |
| `models.py`, `repository.py` | Lưu snapshot, yêu cầu duyệt và quyết định. |
| `router.py`, `schemas.py` | Cung cấp API tạo và liệt kê yêu cầu, nhận quyết định và trả DTO duyệt. |

### 4.3. Multi-agent — các thành phần dự kiến

Một **agent** là thành phần trong module nghiệp vụ dùng model để tạo đề xuất có kiểu dữ liệu cho một nhiệm vụ. Agent nhận ngữ cảnh đã được service chuẩn bị và trả DTO đề xuất hoặc lỗi có kiểu. Ba agent đầu tiên chạy theo thứ tự do workflow điều phối. Cả ba có thể dùng chung model thông qua `LLMPort`.

| Agent dự kiến | Đầu vào do backend chuẩn bị | Đầu ra agent | Bàn giao qua service |
|---|---|---|---|
| `module_planning/agent.py` | Câu hỏi, nguồn hỗ trợ và giới hạn truy vấn. Khi sửa plan, thêm plan hiện hành và lý do yêu cầu sửa. | `PlanProposal` gồm câu hỏi con, tiêu chí, truy vấn và nguồn. | Planning kiểm tra đề xuất và lưu plan theo phiên bản. Workflow chuyển `plan_id` và `plan_version` sang Approval để tạo yêu cầu A1. |
| `module_screening/agent.py` | Candidate thuộc plan A1, title/abstract và danh sách criterion ID hợp lệ. | `ScreeningProposal` gồm `decision`, `criterion_ids` và `reason`. Có thể trả `uncertain` khi thiếu thông tin. | Screening kiểm tra tiêu chí, quyền và ngữ cảnh hiện hành, rồi lưu quyết định có audit. Reading chỉ nhận candidate có quyết định mới nhất là `include`. |
| `module_Reading/agent.py` | Candidate được include, passage từ một bản full text cố định và ID từng passage. | Danh sách `EvidenceProposal` gồm passage ID, excerpt và liên kết câu hỏi con, hoặc lý do thiếu dữ liệu. | Reading ánh xạ ID sang locator và hash của bản nguồn, đối chiếu excerpt rồi lưu. Gap Check nhận `evidence_id` đã lưu cùng thông tin về nguồn thiếu. |

Ví dụ, Reading agent chọn passage `p12` và trả một câu trích. Service đối chiếu câu đó với đúng passage đã cung cấp, lấy `paragraph` cho JATS hoặc `page` cho PDF, rồi ghi `EvidenceRecord` cùng `source_hash`. `source_verified` xác nhận đoạn trích khớp nguồn. Gap Check và reviewer đánh giá mức hỗ trợ của đoạn trích đối với câu hỏi nghiên cứu.

| Vị trí dự kiến dưới `backend/app/` | Trách nhiệm |
|---|---|
| `module_*/agent.py` | Giữ contract đầu vào/đầu ra, prompt đặc thù và kiểm tra cấu trúc proposal. Model nhận tài liệu dưới dạng dữ liệu. Quyền truy cập, chuyển trạng thái và approval thuộc các service. |
| `shared/llm.py` và `shared/adapters/` | Khai báo `LLMPort` và adapter gọi model. Adapter được inject khi lắp workflow, xử lý timeout và chuyển lỗi provider về hợp đồng dùng chung. |
| `workflow/graph.py` và `workflow/transitions.py` | Nối các node LangGraph, dừng tại A1/A2 và chọn cạnh từ kết quả nghiệp vụ đã được backend kiểm tra. |
| `workflow/nodes.py` và `workflow/state.py` | Gọi public service và truyền ID/DTO. State giữ các ID và tiến độ thực thi như `run_id`, plan/version, stage, iteration và approval/snapshot ID. |
| `workflow/cli.py` | Lắp dependencies và chạy hoặc tiếp tục workflow cho một run local. Khi resume, đọc lại trạng thái nghiệp vụ từ PostgreSQL và kiểm tra yêu cầu duyệt còn hiệu lực. |

Các service sở hữu kiểm tra quyền, quy tắc nghiệp vụ, transaction và audit. Với bước gọi model, service chốt ngữ cảnh trong transaction ngắn, gọi agent ngoài transaction rồi kiểm tra lại plan, run version và dữ liệu liên quan trước khi commit. Workflow chuyển ID hoặc DTO kết quả đã được service xác nhận giữa các bước. Các node dùng chung public service với API.

Search dùng provider adapter trên plan đã qua A1. Gap Check áp quy tắc coverage và budget để quyết định bước tiếp theo. Approval lưu quyết định của reviewer trên snapshot. Synthesis và Report tiếp tục dùng các service hiện có. [Kế hoạch tích hợp multi-agent](implement-agent..md) mô tả các mốc triển khai, retry, resume và kiểm thử theo từng vai trò.

## 5. Luồng gọi và ranh giới transaction

1. **Tạo run.** Router tổng đăng ký endpoint Runs. Router module validate DTO và chuyển caller cùng câu hỏi vào service. Service tạo run và event qua persistence port trong cùng transaction, rồi trả DTO để API tạo response.
2. **Duyệt A1.** Planning lưu một plan version. Approval tạo snapshot và request tương ứng. Khi reviewer gửi quyết định, Approval kiểm quyền và snapshot hiện hành. Search chỉ chạy sau khi plan version đó đã qua A1.
3. **Thu thập và đọc.** Workflow gọi Search, Screening, Reading rồi Gap Check. Khi cần gọi provider, service đóng transaction trước khi I/O. Sau I/O, service mở transaction ghi kết quả và kiểm lại run version để loại kết quả đã lỗi thời.
4. **Xử lý khoảng trống.** Khi còn budget và phạm vi giữ nguyên, quay lại Search. Khi cần sửa phạm vi, tạo plan version mới và quay lại A1. Khi thiếu bằng chứng và hết budget, chuyển sang nhánh báo cáo draft.
5. **Duyệt A2 và xuất báo cáo.** Approval kiểm snapshot evidence. Synthesis chỉ dùng evidence từ snapshot đã qua A2. Report ghi references, limitations và trạng thái tương ứng.

Luồng workflow dự kiến dùng các điểm nối ở mục 4.3. API đọc run, danh sách plan và báo cáo gọi trực tiếp service tương ứng.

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

Từ thư mục gốc có thể kiểm tra và khởi động cấu hình DB bằng `docker compose config --quiet` và `docker compose up -d --wait postgres`. Trong Phase 0, sau khi triển khai FastAPI entry point và cấu hình `env.py` cùng `DATABASE_URL`, chạy từ `backend/` bằng `uv run uvicorn app.main:app --reload` và `uv run alembic upgrade head`.

[architecture]: architecture%20%281%29.md
