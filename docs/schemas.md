# Deep Research V3 — Thiết kế schema

> Bản đề xuất triển khai dựa trên [kiến trúc][architecture]. Tên cột, kiểu dữ liệu, ràng buộc và DTO dưới đây là thiết kế dự kiến. Xem [bản đồ codebase](codebase.md) để biết nơi triển khai và trạng thái checkout.

## 1. Quy ước dữ liệu

- PostgreSQL lưu trạng thái nghiệp vụ. SQLAlchemy ánh xạ bảng theo module. Alembic quản lý thay đổi schema.
- Đề xuất dùng UUID cho ID nghiệp vụ, `timestamptz` cho thời điểm và số nguyên dương cho version. Các trường được ghi là tùy chọn có thể nhận `NULL`.
- Lưu định danh, trạng thái và quan hệ cần truy vấn dưới dạng cột có kiểu. Dùng `jsonb` cho cấu trúc lồng nhau như tiêu chí, truy vấn và phạm vi nghiên cứu, với DTO có kiểu để validate trước khi ghi.
- `owner_id` và `actor_id` lấy từ danh tính đã xác thực. Cách lưu tài khoản và mô hình cấp quyền duyệt sẽ được chốt khi triển khai xác thực.
- Ba hợp đồng có mục đích riêng. HTTP DTO validate dữ liệu qua API. Domain contract giữ invariant và dùng trong service. ORM model ánh xạ dữ liệu PostgreSQL.

Đặt ORM model tại `backend/app/module_<tên>/models.py`, quy tắc và kiểu nghiệp vụ tại `backend/app/module_<tên>/domain.py`, và HTTP DTO tại `backend/app/module_<tên>/schemas.py`. Ví dụ, bảng `research_runs` thuộc `module_runs/models.py`, còn `CreateRunRequest` thuộc `module_runs/schemas.py`. Kiểu `WorkflowState` đặt tại `backend/app/workflow/state.py`. Xem [cây thư mục](codebase.md#2-cây-thư-mục-dự-kiến) để tra các đường dẫn đầy đủ.

## 2. Bảng nghiệp vụ theo module

| Module / bảng | Cột chính đề xuất | Quan hệ và ràng buộc |
|---|---|---|
| Runs · `research_runs` | `id`, `owner_id`, `question`, `status`, `stage?`, `state_version`, `created_at`, `updated_at` | Câu hỏi phải có nội dung sau khi trim. `stage` chưa có khi run vừa tạo. Tăng `state_version` khi cập nhật trạng thái. Index đề xuất `(owner_id, created_at)`. |
| Runs · `run_events` | `id`, `run_id`, `sequence`, `event_type`, `stage?`, `actor_id?`, `payload`, `occurred_at` | FK tới run, unique `(run_id, sequence)`. Event phản ánh thay đổi đã commit và phục vụ đọc tiến trình theo thứ tự. |
| Planning · `research_plans` | `id`, `run_id`, `version`, `subquestions`, `criteria`, `queries`, `sources`, `created_at` | Unique `(run_id, version)`. Phiên bản mới khi thay đổi nội dung đã trình duyệt. Search dùng đúng version đã qua A1. |
| Search · `search_attempts` | `id`, `plan_id`, `iteration`, `source`, `query`, `attempt_no`, `status`, `result_count?`, `error_code?`, `started_at`, `finished_at?` | FK tới đúng plan version qua `plan_id`. Lưu từng lần gọi nguồn. Thành công với `result_count = 0` khác lỗi provider. |
| Search · `papers` | `id`, `normalized_doi?`, `external_ids`, `title`, `authors`, `published_year?`, `source_metadata` | Unique DOI đã chuẩn hóa khi có DOI. Khi thiếu DOI, đối chiếu định danh chuẩn trước, rồi mới dùng title với kiểm tra bổ sung. |
| Search · `run_candidates` | `id`, `run_id`, `plan_id`, `paper_id`, `first_seen_at`, `provenance` | Unique `(plan_id, paper_id)`. Provenance giữ các lần search tìm thấy ứng viên, kể cả nhiều nguồn. Plan phải thuộc run. |
| Screening · `screening_decisions` | `id`, `candidate_id`, `version`, `decision`, `criterion_ids`, `reason`, `actor_id`, `created_at` | Unique `(candidate_id, version)`. Giá trị `include`, `exclude`, `uncertain`. Tiêu chí phải thuộc kế hoạch của ứng viên. Backend tự lấy `actor_id` từ danh tính người gọi. |
| Reading · `evidence_records` | `id`, `run_id`, `plan_id`, `plan_version`, `paper_id`, `source_version?`, `source_hash?`, `locator`, `excerpt`, `outcome?`, `effect_size?`, `confidence_interval?`, `population?`, `time_point?`, `comparator?`, `verification_status`, `created_at` | Evidence bắt nguồn từ bài được include trong đúng plan. Giữ bản nguồn qua version hoặc hash. Mỗi record đã đưa vào snapshot phải giữ nguyên nội dung. |
| Gap Check · `gap_assessments` | `id`, `plan_id`, `iteration`, `coverage`, `missing_evidence`, `contradictions`, `budget_used`, `next_action`, `created_at` | Lưu vòng đánh giá và lý do đi tiếp, quay lại search, quay lại A1 hoặc tạo draft. |
| Approval · `approval_requests` | `id`, `run_id`, `plan_id`, `gate`, `snapshot_id`, `status`, `created_at` | `gate` là `A1` hoặc `A2`. Một request ràng buộc đúng run, plan và snapshot. Chỉ request hiện hành ở trạng thái `pending` mới nhận quyết định. |
| Approval · `approval_decisions` | `id`, `approval_request_id`, `actor_id`, `decision`, `reason?`, `decided_at` | FK tới request, unique `approval_request_id` cho một quyết định kết thúc mỗi request. Quyết định yêu cầu sửa hoặc từ chối có lý do. |
| Synthesis · `research_findings` | `id`, `run_id`, `plan_id`, `evidence_snapshot_id`, `findings`, `created_at` | Mỗi claim thực nghiệm tham chiếu một hoặc nhiều evidence ID thuộc snapshot đã qua A2. Cấu trúc claim tách kết quả trích xuất và diễn giải. |
| Report · `research_reports` | `id`, `run_id`, `plan_id`, `finding_id?`, `version`, `status`, `content`, `references`, `limitations`, `created_at` | Unique `(run_id, version)`. `draft` có thể chưa có findings và phải nêu phần còn thiếu. `reviewed` cần findings dựa trên snapshot A2 đã duyệt. |

`approval_snapshots` là bảng bổ sung đề xuất để hiện thực snapshot bất biến theo kiến trúc. Các cột gồm `id`, `run_id`, `plan_id`, `gate`, `payload`, `content_hash`, `created_at`. A1 lưu nội dung phiên bản kế hoạch trình duyệt. A2 lưu tập tham chiếu evidence bất biến, kèm ngữ cảnh phạm vi để xác định chính xác nội dung được duyệt. Bất kỳ thay đổi nào thuộc phạm vi review đều tạo snapshot và request mới, đồng thời đánh dấu request pending cũ là `superseded`. Study Design nằm ngoài MVP và chưa có bảng trong bản thiết kế này.

### Ràng buộc xuyên bảng

- Dùng FK và unique phù hợp cho bản ghi cha, đồng thời kiểm tra hoặc áp dụng FK tổ hợp để đảm bảo các tham chiếu mang cùng `run_id` và `plan_id`. `plan_version` lưu cạnh evidence phải khớp version từ `plan_id`.
- Locator đề xuất chứa kiểu vị trí và giá trị định vị, ví dụ trang PDF hoặc section và đoạn trong HTML. Effect size và CI cần thang đo, cận dưới/cận trên và mức tin cậy nếu nguồn cung cấp. Dùng `null` hoặc trạng thái `unknown` phù hợp khi nguồn thiếu dữ liệu.
- Khi duyệt, kiểm tra quyền reviewer, request pending, snapshot hiện hành và version của run trong cùng transaction. Ghi decision, cập nhật trạng thái nghiệp vụ và ghi run event ngay trong transaction đó.
- Trước khi ghi kết quả từ external call, kiểm tra run còn hoạt động và version/plan vẫn hiện hành. Trạng thái PostgreSQL quyết định kết quả ghi. Workflow checkpoint giữ thông tin để resume.

## 3. Enum và workflow state

| Hợp đồng | Giá trị |
|---|---|
| `RunStatus` | `created`, `running`, `waiting_approval`, `completed`, `partial`, `failed`, `cancelled` |
| `RunStage` | `planning`, `search`, `screening`, `reading`, `gap_check`, `synthesis`, `report` |
| `ApprovalStatus` | `pending`, `approved`, `revision_requested`, `rejected`, `superseded` |
| `ApprovalDecisionType` | `approve`, `request_revision`, `reject`. Ở A1, revision sửa kế hoạch. Ở A2, revision yêu cầu bổ sung bằng chứng. |
| `ReportStatus` | `draft`, `reviewed`. `reviewed` biểu thị snapshot bằng chứng đã qua A2. |

`WorkflowState` chứa `run_id`, `plan_id?`, `plan_version?`, `stage?`, `iteration`, `evidence_snapshot_id?`, `approval_id?`. Các tham chiếu được thiết lập tại bước tạo đối tượng tương ứng. Khi resume, tải lại trạng thái run và approval theo ID trước khi thực thi.

## 4. HTTP DTO đề xuất

Các endpoint dùng tiền tố `/api/v1`. Ký hiệu `?` chỉ trường tùy chọn. Response chứa các trường cần cho client với shape đề xuất sau.

| Endpoint | Request DTO | Response DTO và trường chính |
|---|---|---|
| `POST /runs` | `CreateRunRequest(question)` | `RunResponse(id, question, status, stage?, state_version, created_at, updated_at)` |
| `GET /runs/{id}` | Path ID | `RunResponse` |
| `GET /runs/{id}/events` | Path ID | Danh sách `RunEventResponse(sequence, event_type, stage?, occurred_at, payload)` |
| `POST /runs/{id}/start` | Path ID | `RunResponse` hoặc biên nhận thực thi khi cơ chế tiếp nhận job đã sẵn sàng |
| `GET /runs/{id}/plans` | Path ID | Danh sách `PlanResponse(id, version, subquestions, criteria, queries, sources)` |
| `GET /runs/{id}/candidates` | Path ID | Danh sách `CandidateResponse(id, plan_id, paper_id, title, doi?, sources, screening_status?)` |
| `GET /runs/{id}/evidence` | Path ID | Danh sách `EvidenceResponse(id, plan_version, paper_id, source_version?, source_hash?, locator, excerpt, outcome?, effect_size?, confidence_interval?, population?, time_point?, comparator?, verification_status)` |
| `GET /runs/{id}/approvals` | Path ID | Danh sách `ApprovalResponse(id, gate, snapshot_id, plan_version, status, created_at)` |
| `POST /approvals/{id}/decision` | `SubmitDecisionRequest(snapshot_id, decision, reason?)` | `ApprovalDecisionResponse(approval_id, decision, status, decided_at)` |
| `POST /runs/{id}/cancel` | Path ID | `RunResponse` |
| `GET /runs/{id}/report` | Path ID | `ReportResponse(id, version, status, content, references, limitations)` |

Dùng HTTP 422 cho validation, 404 khi resource không tồn tại hoặc caller không được thấy, và 409 khi state/version/snapshot xung đột. `POST /runs/{id}/start` chỉ trả 202 khi có cơ chế tiếp nhận job đáng tin cậy. Dữ liệu trả qua `payload` và lỗi cần qua DTO công khai để giới hạn trường nội bộ hoặc nhạy cảm.

## 5. Thứ tự tạo migration

`backend/alembic.ini` trỏ đến thư mục migration riêng `backend/app/alembic/`. Đặt revision trong `backend/app/alembic/versions/` và nạp ORM model vào metadata chung qua `backend/app/alembic/env.py`. Revision `a17c3e5d920b` tạo ba bảng `research_runs`, `run_events` và `research_plans`, tiếp sau revision khởi tạo `891cdc76ec2d`.

1. Phase 0 xác minh kết nối DB, Alembic và metadata discovery.
2. Phase 1 tạo Runs, Planning, snapshot và approval cho A1. Kiểm thử FK, unique version và stale approval.
3. Phase 2 thêm Search và Screening. Kiểm thử định danh bài, provenance và khả năng ghi lại nhiều lần tìm cùng một bài.
4. Phase 3 thêm Evidence, Gap Check và luồng A2. Kiểm thử snapshot cũ, nguồn thiếu và giới hạn vòng lặp.
5. Phase 4 thêm Findings và Reports. Kiểm thử claim-to-evidence và nhánh draft.

Đọc migration sinh ra trước khi áp dụng. Kiểm thử migration trên PostgreSQL thật cùng với repository và transaction nghiệp vụ.

[architecture]: architecture%20%281%29.md
