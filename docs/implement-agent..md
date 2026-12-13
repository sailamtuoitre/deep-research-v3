# Kế hoạch tích hợp multi-agent vào Deep Research V3

**Trạng thái** · Đề xuất triển khai · **Đối chiếu** · 2026-12-13, checkout tại `bb36944` và các thay đổi local hiện có.

Nguồn thiết kế gồm [Architecture & Implementation Plan](architecture%20%281%29.md) và [Bản đồ codebase](codebase.md). Kế hoạch này cụ thể hóa Phase 5 và 6, đồng thời xác định các phần Phase 1–4 cần bổ sung để workflow tự vận hành. Các nhận định về hiện trạng dựa trên mã nguồn và test trong checkout. Migration và test backend chưa được chạy khi soạn tài liệu.

## 1. Kết quả cần đạt

Từ một `run_id`, người dùng chạy pipeline bằng CLI, nhận yêu cầu A1, duyệt plan qua API hiện có rồi tiếp tục Search → Screening → Reading → Gap Check. Khi đủ điều kiện trình duyệt, pipeline tạo A2 và dừng. Sau khi reviewer duyệt đúng snapshot, một lần resume tạo findings và báo cáo `reviewed`. Khi hết ngân sách mà còn thiếu bằng chứng, pipeline tạo báo cáo `draft` kèm lý do và nguồn truy xuất được.

Giữ FastAPI, PostgreSQL, Alembic và các service nghiệp vụ trong Modular Monolith. Đợt đầu dùng ba agent có đầu vào và đầu ra cố định, gồm Planning, Screening và Reading. Search dùng adapter hiện tại. Gap Check chọn nhánh bằng quy tắc backend. Synthesis và Report dùng các service hiện có. Mở rộng vai trò agent theo kết quả đánh giá từng bước. Study Design nằm ngoài đợt tích hợp này.

## 2. Xương sống có thể nối ngay

| Module | Điểm nối trong checkout | Phần cần bổ sung khi tự động hóa |
|---|---|---|
| Runs | [Service](../backend/app/module_runs/service.py) quản lý run, khóa và ghi event ở các chuyển tiếp A1/Search. [Domain](../backend/app/module_runs/domain.py) hiện đi đến `searching`, có `plan_revision_requested` và `cancelled`. | Use case hủy run đang chạy, audit kết thúc nếu cần hiển thị trên Runs, phân biệt trạng thái workflow với `RunStatus` hiện tại. |
| Planning | [`create_initial_plan`](../backend/app/module_planning/service.py) tạo plan v1 qua PlanningAgent hoặc trả lại plan đã có. | Bổ sung use case tạo version mới và quay lại A1. |
| A1 và A2 | [Approval service](../backend/app/module_Approval/service.py) xử lý A1 và quyết định của cả hai gate. [A2](../backend/app/module_Approval/evidence.py) dựng snapshot từ Gap mới nhất có `proceed`, evidence đã chọn và quyết định `include` hiện hành. | Resume theo quyết định đã lưu và snapshot còn hiệu lực. Xử lý nhánh A2 yêu cầu bổ sung hoặc từ chối ở workflow. |
| Search | [`execute_search`](../backend/app/module_search/service.py) đọc plan đã duyệt, chạy từng cặp nguồn/query, lưu attempt và provenance. Kiểm lại version sau I/O. | Chạy lại có mục tiêu theo vòng và nhận dạng từng attempt để phục hồi. API hiện tại chạy toàn bộ query đã duyệt mỗi lần gọi. |
| Screening | [`get_criteria` và `record_decision`](../backend/app/module_screening/service.py) xử lý tiêu chí và lịch sử quyết định. | Ghi nguồn quyết định tự động và chốt candidate/criteria khi agent đọc dữ liệu, để tránh ghi chồng quyết định mới của người dùng. |
| Reading | [`get_full_text` và `record_evidence`](../backend/app/module_Reading/service.py) yêu cầu latest screening là `include`, xác minh hash, vị trí và excerpt. JATS dùng `paragraph`, PDF dùng `page`. | Tách đường ghi nội bộ để dùng cùng bản full text đã đưa cho agent. API hiện tại tải lại nguồn khi ghi và cần giữ kiểm tra hash cho caller hiện hành. |
| Gap Check | [`record_assessment`](../backend/app/module_Gap_Check/service.py) xác thực plan và ID evidence, sau đó lưu assessment theo iteration. | Tính coverage, ngân sách và `next_action` ở backend. Kiểm tra latest screening trước khi tính evidence khả dụng. |
| Synthesis và Report | [Synthesis](../backend/app/module_synthesis/service.py) cần snapshot A2 hiện hành. [Report](../backend/app/module_report/service.py) tạo draft theo Gap hoặc reviewed theo finding set hiện hành, kèm references và limitations. | Nối bằng `evidence_snapshot_id` và `finding_id`. Đợt đầu giữ yêu cầu trích nguyên văn của [`verify_claim`](../backend/app/module_synthesis/domain.py). |

Router tổng [API v1](../backend/app/api/v1/router.py) đã đăng ký các module này. Checkout đã có WorkflowState. Xem phần dưới để biết các hàm agent hiện hành và phần điều phối cần bổ sung. Revision cuối trong chuỗi migration đọc được là [`b1c4de73aa96`](../backend/app/alembic/versions/b1c4de73aa96_add_research_reports.py). Bộ [test tích hợp hiện có](../backend/tests/integration/test_runs_api.py) dùng FastAPI TestClient và PostgreSQL, có nhánh A1/Search, evidence, A2/Synthesis và hai loại report để làm mốc tương thích.

### Cách nối từng bước bằng hàm hiện có

CLI nhận `run_id` của run đã tạo. Mỗi node gọi trực tiếp service Python với `caller_id` và `run_id`, rồi chuyển ID của kết quả đã lưu sang node sau. Khi resume, workflow đọc lại plan, quyết định duyệt và kết quả đã lưu trong PostgreSQL.

| Chặng | Hàm gọi và dữ liệu bàn giao |
|---|---|
| Planning → A1 | Gọi `planning.create_initial_plan(db, caller_id=..., run_id=..., agent=...)` để tạo plan v1 hoặc lấy plan đã có. Hàm cần PlanningAgent khi chưa có plan. Gọi `approval.create_request(db, caller_id=..., run_id=...)` để mở A1, rồi trả `approval_id` và `snapshot_id` cho người duyệt. |
| A1 → Search | API quyết định gọi `approval.submit_decision(...)`. Khi resume, lấy dữ liệu bằng `approval.list_requests(...)` và kiểm tra A1 hiện hành. Gọi `search.execute_search(db, caller_id=..., run_id=..., sources=...)`. Search tự gọi `get_approved_plan(...)` để lấy plan đã duyệt và trả danh sách attempt. |
| Search → Screening | Gọi `search.list_candidates(...)`, giữ candidate của plan đang chạy rồi truyền từng `candidate_id` vào `await screening.screen_candidate(session_factory, agent=..., caller_id=..., run_id=..., candidate_id=...)`. Service dựng context, gọi agent và lưu quyết định. Chỉ chuyển candidate có quyết định hiện hành là `include` sang Reading. |
| Screening → Reading | Gọi `await reading.record_agent_evidence(db, caller_id=..., run_id=..., candidate_id=..., provider=..., agent=...)`. Service tải full text, tạo passage index, gọi agent và xác minh đề xuất trước khi lưu. Bàn giao các ID evidence đã lưu cho Gap Check. |
| Reading → Gap Check | Đọc evidence bằng `reading.list_evidence(...)` khi cần dựng lại trạng thái. Node Gap tính coverage và chọn `next_action` theo policy cần bổ sung, rồi gọi `gap_check.record_assessment(..., request=AssessmentCreate(...))` để lưu assessment của plan và iteration. |
| Gap Check → A2 hoặc draft | Với `proceed`, gọi lại `approval.create_request(...)` khi run đã ở `searching`. Service dựng snapshot A2 từ assessment và evidence đủ điều kiện. Dừng và trả ID để reviewer duyệt. Với nhánh draft, gọi `report.create_report(..., request=ReportCreate(...))` để tạo bản nháp dựa trên Gap hiện hành. |
| A2 → Synthesis → Report | Sau khi resume, truyền `evidence_snapshot_id` đã duyệt vào `synthesis.create_findings(..., request=FindingsCreate(...))`. Service kiểm tra snapshot còn hiệu lực. Lấy ID finding trả về để gọi `report.create_report(..., request=ReportCreate(...))` cho report reviewed. |

Các tên module trong bảng là alias để đọc luồng. Node import các hàm từ `service.py` tương ứng. Ví dụ candidate X được Search lưu và Screening đánh dấu `include`. Reading nhận ID của X và lưu evidence E. Gap đưa E vào assessment có `proceed`, A2 chốt E vào snapshot S, rồi Synthesis dùng ID của S để tạo finding cho Report.

Checkout hiện có `WorkflowState` trong `app/workflow/state.py`. Phần cần viết là các wrapper trong `nodes.py` và phần lắp graph trong `graph.py`. Thiết kế LangGraph dự kiến dùng `add_node()` để đăng ký wrapper, `add_edge()` cho các chặng cố định và `add_conditional_edges()` ở các điểm duyệt và Gap Check. Nhánh chờ kết thúc lượt CLI hiện tại. Lần resume chọn node tiếp theo dựa trên các bản ghi hiện hành trong DB.

## 3. Trách nhiệm agent và hợp đồng bàn giao

| Bước | Dữ liệu agent được nhận | Đề xuất agent trả về | Backend quyết định và lưu |
|---|---|---|---|
| Planning | Câu hỏi, danh sách nguồn hỗ trợ, giới hạn query. Khi sửa plan có thêm phiên bản hiện hành và lý do reviewer yêu cầu sửa. | `PlanProposal` gồm subquestions, criteria, queries, sources. | Kiểm tra schema và nguồn hợp lệ, ghi plan/version qua Planning, gọi Approval tạo A1. |
| Screening | Candidate của đúng plan, title/abstract và các criterion ID từ plan A1. | `ScreeningProposal` gồm `decision`, `criterion_ids`, `reason`. Dùng `uncertain` khi metadata thiếu để quyết định. | Kiểm tra candidate, criterion ID, quyền và version. Ghi qua Screening, giữ audit actor và nguồn quyết định. Chỉ `include` đi tiếp. |
| Reading | Candidate đã include, các passage của một bản nguồn cố định, `source_hash` và locator. | Danh sách `EvidenceProposal` gồm passage ID nội bộ, excerpt và subquestion liên quan, hoặc lý do thiếu dữ liệu. | Ánh xạ locator/hash từ đầu vào đáng tin cậy, kiểm tra excerpt và lưu evidence qua Reading. Workflow chỉ chuyển tiếp các `evidence_id` đã lưu. |

Ví dụ bàn giao Reading. Agent chọn passage `p12` và trích một câu. Backend tra `p12` trong tài liệu đã cấp, lấy `paragraph` hoặc `page` tương ứng rồi đối chiếu chuỗi trích dẫn và hash. Output có locator lạ hoặc câu trích ghép từ hai passage bị chặn. Gap nhận ID bằng chứng đã ghi và lý do không truy cập được các nguồn còn lại. Synthesis nhận tập excerpt đã được chốt ở A2.

`source_verified` xác nhận đoạn trích và vị trí trong tài liệu nguồn. Đánh giá một đoạn có trả lời đúng subquestion, có đủ bối cảnh để hỗ trợ claim hoặc có mâu thuẫn với đoạn khác là trách nhiệm riêng của Gap và người duyệt. Coverage của MVP dựa trên subquestion có evidence được liên kết bằng quy tắc rõ ràng. Trước khi dùng ngưỡng tự động, chốt cách liên kết, mẫu số, điều kiện nào đủ để trình A2 và fixture có đáp án. Khi chưa có quy tắc cho một trường hợp, ghi nhận thiếu hoặc cần đánh giá, thay vì nâng coverage dựa trên suy đoán.

Dùng `LLMPort` với ba request/output có kiểu dữ liệu. Chọn một adapter thật ở mốc sau và dùng fake có kết quả ổn định cho test. Kiểm tra schema, số lượng item, giá trị enum và membership của các ID do backend cấp. Tài liệu, abstract và passage được truyền dưới dạng dữ liệu. Quyền gọi provider tìm kiếm, ghi DB, quyết định approval và chuyển cạnh thuộc backend. Timeout hoặc output sai schema trả lỗi có kiểu, theo retry budget của bước. Giữ dữ liệu thiếu dưới dạng `unknown` hoặc bỏ qua trường theo schema.

## 4. Điều phối và trạng thái

~~~mermaid
flowchart TD
    R[Run hiện có] --> P[Planning agent]
    P --> A1{A1 do người dùng duyệt}
    A1 -->|Duyệt| S[Search service]
    A1 -->|Yêu cầu sửa| P
    A1 -->|Từ chối| X[Huỷ hoặc dừng theo trạng thái nghiệp vụ]
    S --> SC[Screening agent]
    SC --> RD[Reading agent]
    RD --> G{Gap Check service}
    G -->|return_to_search| S
    G -->|return_to_a1| P
    G -->|create_draft| D[Draft report]
    G -->|proceed| A2{A2 do người dùng duyệt}
    A2 -->|Yêu cầu bổ sung| G
    A2 -->|Từ chối| X
    A2 -->|Duyệt snapshot hiện hành| SY[Synthesis service]
    SY --> RP[Reviewed report]
~~~

| Kết quả | Cách xử lý đề xuất |
|---|---|
| A1 pending / A2 pending | Runner trả trạng thái chờ cùng `approval_id` và `snapshot_id`. Reviewer gọi `POST /api/v1/approvals/{approval_id}/decision` với `snapshot_id` và quyết định. CLI resume đọc lại DB và xác thực gate/plan/version/snapshot, kể cả khi decision đã có trước lúc resume. |
| `return_to_search` | Chỉ chạy các cặp nguồn/query thuộc plan A1, còn lượt và có mục tiêu gắn với khoảng trống. Tính budget từ số lượt đã cấp phát và kết quả đã lưu. Rỗng hợp lệ, lỗi một phần và tất cả nguồn lỗi có lối xử lý riêng. |
| `return_to_a1` / A1 `request_revision` | Planning ghi plan version mới trong transaction cùng chuyển tiếp Runs và audit, rồi Approval tạo snapshot A1 mới. Giữ lịch sử của phiên bản cũ. Search chỉ mở sau khi A1 của plan mới được duyệt. |
| `proceed` | Chỉ tạo A2 nếu có evidence hợp lệ theo điều kiện hiện tại, toàn bộ evidence đã chọn thuộc plan hiện hành và vượt các quy tắc coverage/mâu thuẫn đã chốt. |
| A2 `request_revision` | Ghi yêu cầu bổ sung, đánh giá lại cách khắc phục và tính vào ngân sách. Chỉ mở A2 mới khi có một assessment hợp lệ phản ánh nội dung thay đổi, tránh tạo vòng mới chỉ bằng cách tăng iteration. |
| `create_draft` | Ghi lý do thiếu evidence/hết budget và giới hạn của nguồn. Report tạo draft từ Gap mới nhất. Provider/LLM lỗi kỹ thuật cần hiện đúng lỗi, tránh báo thành thiếu tài liệu khoa học. |
| Từ chối / hủy | Kết thúc workflow và dừng cấp phát công việc. Use case hủy khi đang chạy cần cập nhật version dưới run lock. Tác vụ đã có phản hồi từ bên ngoài phải kiểm tra lại trước khi ghi. |

Trong MVP, chỉ một tiến trình CLI được phép vận hành một run tại một thời điểm và các node chạy tuần tự. LangGraph dùng node mỏng cùng conditional edges. Trạng thái truyền giữa node gồm `run_id`, `plan_id`, `plan_version`, `stage`, `iteration`, các ID approval/snapshot gần nhất và khóa thực thi bước nếu đã bổ sung. Business state và quyền đọc/ghi lấy từ PostgreSQL. Workflow có thể dùng checkpoint bộ nhớ cho test và chạy local trong một tiến trình. Việc chạy lại sau lần dừng A1/A2 sang tiến trình CLI mới phải dựng lại bước kế tiếp từ DB và bản ghi bước đã commit.

Một chi tiết cần xử lý khi mở rộng Runs: A2 hiện phụ thuộc `RunStatus.SEARCHING` và `run_state_version` trong snapshot. Trong MVP, giữ các guard đang có và trả trạng thái chờ/kết thúc ở lớp workflow. Trước khi đổi trạng thái Runs sang `waiting_approval` hoặc `completed`, bổ sung hợp đồng chuyển tiếp cho A2/Report và test hiệu lực snapshot sau khi state version thay đổi.

## 5. Vị trí code và tính toàn vẹn khi chạy lại

| Vị trí đề xuất | Trách nhiệm |
|---|---|
| `app/workflow/graph.py`, `state.py`, `transitions.py` | Nối workflow, giữ ID đang chạy và chọn cạnh từ kết quả có kiểu do service trả về. |
| `app/workflow/nodes.py`, `cli.py` | Node gọi public service và trả ID/DTO. CLI lắp runner, resolve owner từ cấu hình local và xuất trạng thái dựa trên kết quả đã lưu. |
| `app/module_planning/agent.py`, `app/module_screening/agent.py`, `app/module_Reading/agent.py` | Contract, prompt và kiểm tra proposal đặc thù từng vai trò. Khi prompt đủ lớn mới tách file theo module. |
| `app/shared/llm.py`, `app/shared/adapters/` | Port dùng chung và adapter model được inject ở điểm lắp ráp. Đọc cấu hình qua `core/config.py`. |
| Các `service.py`, `domain.py` và repo/module hiện có | Nghiệp vụ, version, persistence và audit. Bổ sung truy vấn public khi workflow cần đọc plan hiện hành hay trạng thái approval. |

Workflow mở session riêng theo use case qua dependency, đóng session xong mới chuyển node. Mẫu cho bước có I/O là đọc và chốt input trong transaction ngắn → gọi provider/LLM ngoài transaction → khóa run và tái kiểm tra ngữ cảnh → ghi kết quả. Run version là một phần của điều kiện. Screening và Reading cần kiểm thêm ID quyết định mới nhất, Reading cần kiểm hash của bản nguồn đã dùng, còn Synthesis kiểm lại A2 và digest hiện hành. Tách phần hạ tầng lắp adapter ra khỏi router khi CLI và HTTP cần dùng chung.

Trước khi chạy CLI qua hai phiên hoặc bật retry, chọn khóa ổn định theo bước, ví dụ `(run_id, plan_id, stage, iteration, item_key)`. `item_key` là candidate, cặp nguồn/query hoặc snapshot tùy bước. Ưu tiên khóa và kết quả đã có nếu hợp đồng tương đương. Bổ sung bản ghi bước tối thiểu khi thiếu chỗ lưu khóa, mã lỗi và ID đầu ra. Mỗi khóa phải có ràng buộc duy nhất. Với bước ghi nhiều lần như Search, theo dõi từng cặp nguồn/query để tiếp tục phần dang dở. Việc đánh dấu một kết quả đã ghi cần nằm trong cùng transaction với thay đổi nghiệp vụ hoặc có đường đối soát theo khóa duy nhất. Kiểm thử sự cố giữa commit và checkpoint, đồng thời kiểm tra một request ghi thủ công không ghi chồng dữ liệu mới của agent và ngược lại.

Ghi log theo `run_id`, plan version, step, attempt, thời gian, lỗi và phiên bản prompt/model ở mức metadata. Giữ audit actor và nguồn quyết định riêng. Các giới hạn theo run gồm số vòng Search, số tài liệu, số lần gọi model và deadline. Chốt ngưỡng cấu hình qua fixture đánh giá. Log dùng metadata và ID thay cho nội dung tài liệu, prompt, thông tin xác thực hoặc dữ liệu nhạy cảm.

## 6. Trình tự triển khai

| Mốc | Công việc | Điều kiện đóng mốc |
|---|---|---|
| **MA-01 · Baseline và điểm nối service** | Chạy migration và test trên PostgreSQL kiểm thử. Chụp hành vi A1/A2, HTTP DTO, status code và truy xuất evidence/report. Nối các public service tối thiểu để lấy trạng thái run, plan và approval hiện hành. | Tái hiện được approved plan → source-verified evidence → A2 → reviewed report, và nhánh draft. Xác định baseline của các thay đổi API/logging local trước khi sửa code. |
| **MA-02 · Workflow CLI với dữ liệu cố định** | Dùng Planner template, fake provider, đề xuất Screening/Reading cố định và một Gap policy deterministic. Nối LangGraph từ Planning đến Report, hai điểm chờ và resume qua DB. Thêm idempotency cho các bước ghi có nguy cơ lặp. | Hai run độc lập đi hết nhánh `reviewed` và `draft`. Chạy CLI lần mới ở từng cổng duyệt tiếp tục đúng bước. Resume trùng và restart sau khi commit giữ nguyên ID kết quả. |
| **MA-03 · Gắn agent lần lượt** | Gắn Planning → Screening → Reading, mỗi lần một contract và fixture. Tách đường ghi Reading từ nguồn đã tải, giữ đường kiểm hash của HTTP. Bật một adapter LLM thật sau khi fake chạy ổn. | Mỗi agent qua test output hợp lệ/sai schema, quyền, persistence/readback và giao nhận DTO. Sai citation, criteria ID lạ, hoặc draft plan có nguồn ngoài tập hỗ trợ đều bị chặn. |
| **MA-04 · Vòng phản hồi, budget và hủy** | Thêm Search theo mục tiêu, plan revision và A1 mới, xử lý yêu cầu bổ sung của A2 và use case hủy giữa I/O. Dùng policy Gap để tính budget/route trong service. | Chạy được từng nhánh `return_to_search` và `return_to_a1`, A2 revision, hủy trong lúc provider đang gọi, stale approval, timeout và hết budget. Search cũ không được ghi vào plan mới. |
| **MA-05 · Runtime API khi cần chạy nền** | Dùng PostgreSQL cho tiếp nhận job nguyên tử và worker có cơ chế claim/lease; checkpoint bền vững cho thực thi nếu cần. Bổ sung start/cancel/progress API sau khi kiểm thử job. | Restart/claim lại được job, resume đồng thời không nhân đôi artifact, job stale không ghi đè. `POST /api/v1/runs/{id}/start` chỉ trả `202` sau khi job được ghi bền vững. |

Ở MA-02 chỉ mở những cạnh đã có use case và fixture. Khi gặp A1 yêu cầu sửa hoặc A2 yêu cầu bổ sung, trả trạng thái dừng rõ ràng cho đến khi MA-04 hoàn thành. Giữ thứ tự triển khai từng contract rồi đến persistence, adapter, và test kiểu dữ liệu API nếu có thay đổi HTTP. Retry/error contract của MA-03 cần được kiểm chứng với fixture trước khi gọi nguồn hoặc model thật.

## 7. Ma trận nghiệm thu

| Lớp | Ca kiểm thử cần có |
|---|---|
| Unit / contract | DTO hợp lệ, sai schema, ID ngoài đầu vào, `uncertain`, passage/locator sai, một excerpt có số liệu khác nguồn. Coverage và cạnh workflow với cùng đầu vào cho cùng kết quả. |
| PostgreSQL / migration | Tạo DB kiểm thử sạch và nâng từ revision trước. Kiểm tra unique key, audit, replay khi commit xong nhưng checkpoint chưa ghi, hủy đồng thời với ghi kết quả và thao tác thủ công đổi screening. |
| API / readback | Giữ DTO, 404/409/422 và quy tắc owner của các API đã có. Đọc lại đúng plan version, attempt/provenance, decision, evidence, approval, finding và report. |
| E2E với fake | Chặn Search trước A1. Chặn Synthesis trước A2. Đổi screening/assessment làm stale snapshot. Chạy qua `reviewed`, `draft`, vòng bổ sung hữu hạn, đổi scope quay lại A1 và hủy khi đang chờ hoặc đang I/O. |
| Chạy thật và đánh giá | Smoke test theo hai nguồn hiện có khi khả dụng, tách lỗi nguồn với kết quả rỗng. Dùng bộ mẫu được reviewer chấm để đo precision/recall Screening, độ đúng locator/excerpt, hỗ trợ claim, coverage và chi phí/latency mỗi run. |

Một bài test bàn giao hoàn chỉnh cần truy vết được `run_id` → `plan_id/version` → `candidate_id` → quyết định `include` → `evidence_id/hash/locator` → `assessment_id` → `snapshot_id` và quyết định A2 → `finding_id` → report version. Báo cáo `reviewed` xác nhận nó dùng snapshot bằng chứng đã duyệt. Việc duyệt báo cáo cuối và kết luận khoa học vẫn thuộc reviewer có chuyên môn.

## 8. Các quyết định trước khi triển khai

- **MA-01** · Chốt dữ liệu fixture cho một đường đủ bằng chứng và một đường thiếu bằng chứng. Đây là phần có thể bắt đầu trước khi chọn model.
- **MA-02** · Chốt các giới hạn demo và quy tắc coverage dùng trong fixture. Điểm nối đầu tiên là một run đọc được snapshot A1, dừng, resume và dùng public Search service với fake source.
- **MA-03** · Chọn provider/model dựa trên structured output, chi phí và chất lượng ở mỗi vai trò. Khả năng ghép đoạn hoặc diễn đạt lại claim cần contract xác minh riêng nếu mở rộng Synthesis.
- **MA-05** · Quyết định thời điểm mở API chạy nền khi thực tế sử dụng cần worker. SSE, distributed queue và transactional outbox thuộc các bước mở rộng khi có nhu cầu tương ứng.

