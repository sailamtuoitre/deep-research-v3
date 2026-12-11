# Deep Research V3 — Architecture & Implementation Plan

> Version: 0.1.0 · Status: Proposed · Architecture: Modular Monolith · Strategy: Business Logic First

## 1. Mục tiêu và phạm vi

Xây dựng hệ thống hỗ trợ nghiên cứu khoa học có khả năng lập kế hoạch, tìm kiếm tài liệu, sàng lọc, trích xuất bằng chứng, phát hiện khoảng trống, kiểm duyệt và xuất báo cáo có nguồn truy xuất được.

MVP ưu tiên một pipeline hoàn chỉnh từ câu hỏi đến báo cáo. Study Design là module mở rộng, chưa nằm trên đường găng. Không coi báo cáo AI là kết luận lâm sàng đã được xác nhận.

### Nguyên tắc

- Business Logic First: nghiệp vụ không phụ thuộc FastAPI, LangGraph hoặc SDK của LLM.
- Contract First: định nghĩa input/output và lỗi trước khi tích hợp.
- Modular Monolith: một ứng dụng triển khai, ranh giới module rõ ràng.
- PostgreSQL là nguồn sự thật của dữ liệu nghiệp vụ.
- Human-in-the-loop: A1 duyệt kế hoạch; A2 duyệt snapshot bằng chứng.
- Evidence First: không tạo nhận định thực nghiệm không có bằng chứng hỗ trợ.
- Đơn giản trước, tối ưu hạ tầng sau; không trì hoãn kiểm thử hoặc tính toàn vẹn dữ liệu.

## 2. Kiến trúc tổng thể

```mermaid
flowchart TD
    C[Frontend / Client] --> API[FastAPI Router]
    API --> UC[Application Services]
    API --> W[Workflow Orchestrator]
    W --> UC
    UC --> D[Domain Rules]
    UC --> P[Ports]
    A[Infrastructure Adapters] -. implements .-> P
    A --> DB[(PostgreSQL)]
    A --> LLM[LLM Provider]
    A --> SRC[Research APIs / Full text]
    A --> FS[Artifact Storage]
```

API có thể gọi trực tiếp use case CRUD; không bắt buộc đi qua workflow. Workflow chỉ điều phối các use case liên module. Adapter được inject tại composition root. Domain không import adapter, ORM, FastAPI hoặc LangGraph.

## 3. Cấu trúc thư mục

Xem [cây thư mục trong bản đồ codebase](codebase.md#2-cây-thư-mục-dự-kiến) và [trạng thái checkout](codebase.md#1-trạng-thái-checkout-khi-soạn-tài-liệu).

- Mỗi module nghiệp vụ là một package trực tiếp dưới `backend/app/`, ví dụ `module_runs/` và `module_search/`. Dùng dấu gạch dưới để import được bằng cú pháp Python, ví dụ `from app.module_runs.models import ResearchRun`. `backend/app/workflow/` điều phối use case giữa các module.
- `backend/app/main.py` đăng ký router tại `backend/app/api/v1/router.py`. Các thư mục dùng chung là `core/`, `db/` và `shared/` dưới `backend/app/`.
- `backend/tests/` chứa unit, integration và e2e test. [Thiết kế schema](schemas.md#1-quy-ước-dữ-liệu) mô tả vị trí ORM model, DTO và workflow state.

### Thư mục migration Alembic

`backend/alembic.ini` cấu hình `script_location = %(here)s/app/alembic`. Alembic có thư mục riêng ngang hàng với `db/` và các package nghiệp vụ trong `backend/app/`.

```text
backend/
├── alembic.ini
└── app/
    ├── alembic/
    │   ├── env.py
    │   ├── script.py.mako
    │   └── versions/
    ├── db/
    └── module_runs/    (dự kiến)
```

`alembic/versions/` lưu các thay đổi schema theo revision. `db/` giữ declarative base và là nơi cấu hình session. ORM model của từng module sẽ nằm trong `module_<tên>/models.py`.

### Module template

```text
module_search/
├── __init__.py
├── domain.py          # Entity, value object, invariant
├── service.py         # Application use cases
├── ports.py           # Protocol cho dependency bên ngoài
├── models.py          # SQLAlchemy ORM
├── repository.py      # Persistence adapter
├── schemas.py         # HTTP DTO
├── router.py          # HTTP endpoints nếu cần
├── dependencies.py    # Dependency injection
├── exceptions.py
└── adapters/
    ├── pubmed.py
    ├── semantic_scholar.py
    └── arxiv.py
```

Chỉ tạo file khi có trách nhiệm thực tế. Không tạo generic base service/repository nếu chưa có nhu cầu. Module nội bộ không bắt buộc có router.

## 4. Business contracts và quyền sở hữu

| Module | Input | Output / dữ liệu sở hữu | Quy tắc bắt buộc |
|---|---|---|---|
| Runs | User, research question | ResearchRun, RunEvent | Chuyển trạng thái hợp lệ, phân quyền, lịch sử |
| Planning | Research question | ResearchPlan version | Subquestions, criteria, queries, sources rõ ràng; duyệt A1 trước search |
| Search | Approved plan, queries | SearchAttempt, CandidatePaper | Nguồn được duyệt, chuẩn hóa metadata, dedup, ghi nhận lỗi từng nguồn |
| Screening | Candidates, criteria | ScreeningDecision | Include/exclude/uncertain, lý do và tiêu chí liên quan |
| Reading | Included papers | EvidenceRecord | Trích xuất đúng nguồn, locator, unknown nếu thiếu, không bịa số liệu |
| Gap Check | Evidence, plan | GapAssessment | Kiểm coverage, mâu thuẫn, bằng chứng thiếu; giới hạn vòng lặp |
| Approval | Immutable snapshot | ApprovalRequest, ApprovalDecision | A1/A2, audit, không duyệt snapshot lỗi thời |
| Synthesis | Approved evidence | ResearchFindings | Mỗi claim có evidence ID; phân biệt kết quả và diễn giải |
| Report | Findings, provenance | ResearchReport | References, limitations, trạng thái draft/reviewed rõ ràng |
| Study Design | Research gaps | StudyProtocol | Ngoài MVP; đề xuất không được trình bày như nghiên cứu đã thực hiện |

### Quy tắc giao tiếp

Module chỉ truy cập public service/contract của module khác; không import ORM hoặc repository nội bộ của module khác. Workflow truyền ID và DTO, không truyền SQLAlchemy session hoặc entity đang gắn session. Tránh dependency vòng tròn. Shared chỉ chứa abstraction thực sự dùng chung.

## 5. Workflow nghiệp vụ

```mermaid
flowchart TD
    R[Create Run] --> P[Planning]
    P --> A1{A1: Plan approval}
    A1 -->|Revise| P
    A1 -->|Approve| S[Search]
    S --> SC[Screening]
    SC --> RD[Reading]
    RD --> G{Gap Check}
    G -->|Missing evidence and budget available| S
    G -->|Sufficient for review| A2{A2: Evidence approval}
    G -->|Budget exhausted / insufficient| D[Draft report with limitations]
    A2 -->|Request more evidence| G
    A2 -->|Approve| SY[Synthesis]
    SY --> RP[Reviewed evidence report]
    A1 -->|Reject / cancel| X[Cancelled]
    A2 -->|Reject / cancel| X
```

Nếu Gap Check cần thay đổi phạm vi, tiêu chí hoặc nguồn ngoài kế hoạch đã duyệt, tạo plan version mới và quay lại A1. A2 yêu cầu bổ sung phải ghi rõ yêu cầu và không được tự động lặp vô hạn. Mọi nhánh có giới hạn retry/budget. Báo cáo reviewed chỉ có nghĩa là dựa trên snapshot bằng chứng đã duyệt, không mặc nhiên là báo cáo cuối đã được chuyên gia duyệt.

### State management

- Run status: `created`, `running`, `waiting_approval`, `completed`, `partial`, `failed`, `cancelled`.
- Stage: `planning`, `search`, `screening`, `reading`, `gap_check`, `synthesis`, `report`.
- Approval status: `pending`, `approved`, `revision_requested`, `rejected`, `superseded`.
- Workflow state tối thiểu: run_id, plan_id, plan_version, stage, iteration, evidence_snapshot_id, approval_id.
- PostgreSQL quản lý business state; LangGraph checkpoint chỉ phục vụ resume thực thi.
- Kiểm tra version và trạng thái hiện hành trước khi commit kết quả; không cho task cũ ghi đè run mới.

## 6. Persistence và transaction

Dùng một PostgreSQL database cho MVP, phân bảng theo module; Alembic quản lý migration. Một transaction cho mỗi thay đổi nghiệp vụ nguyên tử. Không giữ transaction trong lúc gọi LLM/API bên ngoài. Service hoặc unit of work quản lý commit; repository không tự commit tùy tiện.

Các bảng dự kiến: research_runs, run_events, research_plans, search_attempts, papers, run_candidates, screening_decisions, evidence_records, gap_assessments, approval_requests, approval_decisions, research_findings, research_reports.

Dùng foreign key, unique constraint và index phù hợp. Tách paper metadata khỏi candidate theo run. Dedup DOI chuẩn hóa, sau đó đối chiếu identifier/title có kiểm soát; không hợp nhất mù quáng theo title. Evidence lưu run_id, plan_version, paper_id, source version/hash, locator, excerpt, outcome, effect size, CI, population, time point, comparator và trạng thái verification nếu phù hợp. Trường thiếu là null/unknown, không suy diễn.

Approval snapshot bất biến; mọi thay đổi bằng chứng thuộc phạm vi duyệt phải tạo snapshot mới. Lưu audit actor, timestamp, reason. Không lưu secret hoặc dữ liệu nhạy cảm trong log.

## 7. API contract đề xuất

| Method | Endpoint | Use case |
|---|---|---|
| POST | /api/v1/runs | Tạo research run |
| GET | /api/v1/runs/{id} | Đọc trạng thái |
| GET | /api/v1/runs/{id}/events | Lịch sử tiến trình |
| POST | /api/v1/runs/{id}/start | Bắt đầu workflow |
| GET | /api/v1/runs/{id}/plans | Đọc kế hoạch |
| GET | /api/v1/runs/{id}/candidates | Đọc kết quả search |
| GET | /api/v1/runs/{id}/evidence | Đọc bằng chứng |
| GET | /api/v1/runs/{id}/approvals | Đọc yêu cầu duyệt |
| POST | /api/v1/approvals/{id}/decision | Quyết định trên snapshot/version |
| POST | /api/v1/runs/{id}/cancel | Hủy run |
| GET | /api/v1/runs/{id}/report | Đọc báo cáo |

Router chỉ validate, authorize, gọi service và map response. Dùng 422 cho validation, 404 cho resource không tồn tại/không được phép thấy, 409 cho xung đột version/state. Long-running start trả 202 chỉ khi đã có cơ chế tiếp nhận job đáng tin cậy; trước đó chạy pipeline bằng CLI/test runner để kiểm chứng nghiệp vụ. Không giữ HTTP request chờ toàn bộ pipeline trong production.

## 8. Ports và adapters

```python
from typing import Protocol

class SearchSourcePort(Protocol):
    async def search(self, query: SearchQuery) -> list[Paper]: ...

class LLMPort(Protocol):
    async def generate(self, request: GenerationRequest) -> GenerationResult: ...
```

Đây là chữ ký minh họa; các DTO cần được định nghĩa trước khi sử dụng. Adapter chịu trách nhiệm HTTP, auth, timeout, parse và map lỗi. Service quyết định retry policy, partial result và nghiệp vụ. LLM output phải validate schema; coi nội dung tài liệu bên ngoài là dữ liệu không đáng tin cậy, không phải instruction. Không cho LLM tự quyết định approval hoặc quyền truy cập.

## 9. Kế hoạch triển khai theo thứ tự

### Phase 0 — Foundation
- [x] Khởi tạo FastAPI và uv (theo tiến độ người dùng đánh dấu; chưa kiểm tra repository).
- [ ] PostgreSQL, SQLAlchemy, Alembic, config, error mapping.
- [ ] Thiết lập pytest, fake adapters, migration test.
- Exit: health endpoint, DB connection và migration chạy được.

### Phase 1 — Runs + Planning + A1
- [ ] Run aggregate, state transitions, repository, CRUD.
- [ ] Planning contracts, structured output, versioning.
- [ ] Approval snapshot và A1 decision.
- Exit: tạo run, lập kế hoạch, duyệt đúng version; không search khi chưa duyệt.

### Phase 2 — Search + Screening
- [ ] SearchSourcePort, fake adapter, một nguồn thật trước.
- [ ] Normalize, dedup, provenance, partial failure, timeout.
- [ ] Screening rules và decision audit.
- Exit: approved plan tạo danh sách bài có quyết định sàng lọc và truy xuất nguồn.

### Phase 3 — Reading + Gap Check + A2
- [ ] Full-text retrieval, locator, evidence extraction.
- [ ] Kiểm tra số liệu và hỗ trợ ngữ nghĩa; giữ unknown.
- [ ] Coverage, contradiction, budget và stop condition.
- [ ] A2 approval trên evidence snapshot bất biến.
- Exit: evidence có thể kiểm tra thủ công; thiếu evidence không bị đánh dấu đủ; snapshot cũ không thể duyệt.

### Phase 4 — Synthesis + Report
- [ ] Claim-to-evidence mapping, limitations, references.
- [ ] Draft report cho thiếu bằng chứng; reviewed-evidence report cho snapshot được duyệt.
- Exit: báo cáo hoàn chỉnh có nguồn và không có claim thực nghiệm thiếu hỗ trợ.

### Phase 5 — Workflow integration
- [ ] Kết nối service bằng LangGraph nodes mỏng.
- [ ] Conditional edges, interrupt/resume A1/A2.
- [ ] E2E happy path, partial path, cancellation, resume.
- Exit: một run hoàn chỉnh và một run thiếu bằng chứng chạy được từ đầu đến cuối.

### Phase 6 — Runtime hardening
- [ ] Worker/queue khi cần thực thi bất đồng bộ bền vững.
- [ ] Transactional outbox nếu cần đồng bộ DB với queue; idempotency, lease/fencing.
- [ ] SSE progress, structured logs, monitoring, rate limits.
- Exit: restart/retry không làm mất trạng thái hoặc nhân đôi kết quả nghiệp vụ.

Không cần hoàn thành mọi tối ưu Phase 6 để demo CLI, nhưng phải có runtime đáng tin cậy trước khi cung cấp API start bất đồng bộ cho production.

## 10. Testing strategy

| Level | Phạm vi |
|---|---|
| Unit | Domain rules, service với fake ports, state transitions, dedup, coverage |
| Integration | PostgreSQL thật, migrations, repository, provider adapters |
| Contract | DTO schema, adapter output, lỗi và compatibility |
| E2E | A1 → Search → Screening → Reading → Gap → A2 → Report |
| Evaluation | Screening precision/recall, claim support, locator accuracy, coverage |

Test bắt buộc: query rỗng; provider timeout; tất cả nguồn lỗi; duplicate; thiếu full text; evidence không hỗ trợ claim; stale approval; retry trùng; budget exhausted; cancellation. Phân biệt search thất bại với search thành công nhưng không có kết quả. Dùng fixture cố định cho test tự động; đánh giá nguồn thật riêng. Không công bố metric chưa đo.

## 11. Definition of Done

- [ ] Input/output và business invariants rõ ràng.
- [ ] Logic độc lập với HTTP và workflow engine.
- [ ] Unit tests cho happy path và failure path.
- [ ] Integration tests cho persistence/adapters nếu có.
- [ ] Không truy cập trực tiếp nội bộ module khác.
- [ ] Migration, audit và error handling phù hợp.
- [ ] Tài liệu cách gọi và giới hạn đã biết.

## 12. Quy tắc triển khai dành cho Codex

1. Đọc architecture.md và code hiện có trước khi thay đổi.
2. Chọn một use case nhỏ; nêu contract, invariant, file cần sửa và acceptance criteria.
3. Viết test cho business rule; triển khai domain/service trước adapter/router.
4. Không thêm dependency hoặc thay đổi kiến trúc ngoài phạm vi nếu chưa có lý do và phê duyệt.
5. Không đưa business logic vào router, ORM repository hoặc LangGraph node.
6. Chạy test liên quan; báo lệnh, kết quả thực tế, lỗi còn lại. Không tuyên bố pass nếu chưa chạy.
7. Cập nhật tài liệu khi thay đổi contract hoặc quyết định kiến trúc.

## 13. Quyết định và giới hạn hiện tại

- ADR-001: Modular Monolith thay vì Microservices để giảm chi phí vận hành.
- ADR-002: PostgreSQL duy nhất cho MVP; chưa cần nhiều database độc lập.
- ADR-003: LangGraph là orchestration adapter, không phải nơi sở hữu nghiệp vụ.
- ADR-004: A1/A2 là cổng kiểm duyệt; snapshot/version bảo vệ tính nhất quán.
- ADR-005: Study Design, distributed worker và tối ưu nâng cao triển khai sau pipeline cốt lõi.
- Các endpoint, bảng và phase là đề xuất thiết kế, chưa được đối chiếu với source code thực tế. Chưa có kết quả chạy test hoặc benchmark trong tài liệu này.

**Bước tiếp theo:** hoàn thiện Phase 0 còn thiếu, sau đó triển khai vertical slice Runs → Planning → A1 trước khi mở rộng Search.
