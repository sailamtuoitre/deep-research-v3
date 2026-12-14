# Kế hoạch nối Gap Check → A2 → Synthesis → Report

**Mốc đầu vào:** checkout tại `21f260f`. Workflow đã qua Screening. A2, Synthesis và Report có service và API riêng. Các bước Reading và Gap Check trong workflow được đặc tả tại [Screening → Reading](screening-reading.md) và [Reading → Gap Check](reading-gapcheck.md). Kế hoạch này tiếp tục từ `gap_assessment_id` đã commit và dùng các hợp đồng bàn giao được đề xuất ở hai mốc đó.

## 1. Mục tiêu và điểm hoàn thành

| Gap Check đã lưu | Luồng tự động | Kết quả của lượt gọi |
| --- | --- | --- |
| `proceed` và assessment còn hiệu lực | Tạo hoặc lấy lại A2 của đúng assessment → chờ reviewer → resume sau quyết định `approve` hợp lệ → tạo findings → tạo report `reviewed`. | Trước khi duyệt trả `workflow_outcome="waiting_a2"`, `a2_approval_id`, `evidence_snapshot_id`. Sau khi report commit trả `report_id`, `report_version`, `report_status="reviewed"`. |
| `create_draft` và assessment còn hiệu lực | Tạo report `draft` từ assessment và evidence khả dụng, kèm các giới hạn đã ghi. | Trả `report_id`, `report_version`, `report_status="draft"`. Có thể có draft với danh sách tham chiếu rỗng. |
| `return_to_search` hoặc `return_to_a1` | Bàn giao cho use case vòng phản hồi đã được lắp theo kế hoạch trước. Với runtime chưa bật vòng phản hồi, kết thúc lượt gọi với hành động và lý do đã lưu. | Trả `gap_assessment_id`, `gap_next_action` và lý do. |
| Assessment stale hoặc A2 yêu cầu sửa/từ chối | Dừng đúng giai đoạn với ID và mã nguyên nhân. Khi có đầu vào mới hợp lệ, dựng lại từ PostgreSQL và xử lý snapshot mới. | Lỗi/rẽ nhánh có kiểu. Findings và report hiện có vẫn truy xuất được theo lịch sử. |

Ví dụ, assessment G1 trả `proceed` và chọn evidence E1 từ quyết định Screening D1. Workflow mở yêu cầu duyệt Q1 ở A2 cho snapshot S1. Reviewer thấy G1, E1 và giới hạn nguồn trên payload S1. Khi reviewer duyệt đúng S1, runner tạo finding set F1 và report R1. Lần gọi lại cùng ngữ cảnh trả lại Q1/S1, F1 và R1. Nếu D1 đã bị D2 thay thế trước lúc duyệt, S1 không còn dùng được. Reading và Gap tính lại trên quyết định hiện hành trước khi tạo A2 mới.

`reviewed` là report được tạo từ một snapshot bằng chứng đã được duyệt ở A2. Reviewer có chuyên môn vẫn chịu trách nhiệm đánh giá bằng chứng, diễn giải và kết luận cuối. Bản `draft` ghi rõ khoảng trống và dùng tham chiếu truy vết được khi có.

## 2. Bản đồ codebase và ranh giới module

| Điểm đọc | Checkout hiện tại | Việc cần triển khai |
| --- | --- | --- |
| [Gap Check service](../backend/app/module_Gap_Check/service.py), [repository](../backend/app/module_Gap_Check/repository.py) | Lưu assessment theo plan và số thứ tự, đọc lịch sử. Các trường tự tính và `workflow_context` thuộc kế hoạch Reading → Gap Check. | Cung cấp `read_latest_assessment()` theo contract của mốc trước và public validator kiểm assessment workflow với snapshot Reading/Search hiện hành. |
| [Approval service](../backend/app/module_Approval/service.py), [A2 evidence](../backend/app/module_Approval/evidence.py), [repository](../backend/app/module_Approval/repository.py) | A2 tạo snapshot từ assessment `proceed`, evidence và latest Screening `include`. Có resolve gate, ghi quyết định và kiểm hash. `get_or_create_a2()` ở phần stage hiện chỉ nhận `run_id`/`actor_id`. A2 đọc repository Gap trực tiếp. | Bổ sung guard `expected_assessment_id`, kiểm đúng ID quyết định đã được Gap dùng, dùng public contract Gap. Chốt một đường tạo/đọc lại A2 dùng chung cho API và workflow. |
| [Synthesis service](../backend/app/module_synthesis/service.py), [domain](../backend/app/module_synthesis/domain.py), [models](../backend/app/module_synthesis/models.py) | `create_findings()` chỉ ghi từ snapshot A2 đã duyệt và còn hiệu lực. `verify_claim()` kiểm nguyên văn. Một finding set cho một snapshot. `list_findings()` tính `current`/`stale` khi đọc. | Tái sử dụng khi workflow gọi. Công bố đường đọc finding set duy nhất theo ID trong transaction caller để Report lấy đúng kết quả. |
| [Report service](../backend/app/module_report/service.py), [schemas](../backend/app/module_report/schemas.py), [repository](../backend/app/module_report/repository.py) | `draft` yêu cầu Gap `create_draft`. `reviewed` yêu cầu finding set hiện hành. Báo cáo lưu `content`, `references`, `limitations`, phiên bản theo run. Chạy lại so JSON với report mới nhất. | Kiểm đúng assessment/snapshot mà graph bàn giao, tương thích version, nguồn trích dẫn và replay. Dùng public reader theo ID thay cho lọc cả lịch sử khi đã biết ID. |
| [Workflow graph](../backend/app/workflow/graph.py), [steps](../backend/app/workflow/steps.py), [state](../backend/app/workflow/state.py), [nodes](../backend/app/workflow/nodes.py), [transitions](../backend/app/workflow/transitions.py) | Checkout B6 mới tới Screening. Hai kế hoạch trước bổ sung Reading và Gap Check. `RunStage` có Reading, Gap, Synthesis và Report. | Thêm node A2, Synthesis và Report. Trả trạng thái chờ/dừng, dựng lại từ DB khi resume. |

| Module | Sở hữu | Bên khác gọi qua |
| --- | --- | --- |
| Gap Check | Hành động tiếp theo, phép tính và fingerprint từ context đã lưu. | DTO đọc assessment và hàm xác thực nó với context hiện hành. |
| Approval | Snapshot, yêu cầu A2, quyết định, check hiệu lực và DTO `ApprovedEvidenceSnapshot`. | `get_or_create_a2()`, hàm đọc gate hiện hành, `get_approved_snapshot()` và API quyết định. |
| Synthesis | Tập findings theo snapshot và quy tắc `verify_claim()`. | `create_findings()` và public reader theo finding set ID với trạng thái hiện hành. |
| Report | Nội dung báo cáo, provenance, giới hạn, version và readback. | `create_report()`, `get_report()` và public reader phục vụ resume nếu cần. |
| Workflow | Cạnh, thứ tự gọi, trạng thái lượt chạy và các ID bàn giao. | `run_workflow(run_id, actor_id=..., steps=...)`. |

Domain giữ quy tắc và kiểu dữ liệu. Service quản lý transaction và quyền. Repository chỉ truy cập bảng do module sở hữu. Đường gọi giữa các module dùng public service hoặc query đã định kiểu. Ví dụ A2 gọi `Gap_Check.queries.read_latest_assessment()` theo kế hoạch trước, thay import `gap_repository`. Khi A2 tái kiểm fingerprint qua Gap → Reading/Search/Screening, tách đường đọc A1 hiện hành thành `module_Approval/a1_queries.py` và chuyển các lời gọi `get_approved_plan()` trên chính đường đọc này sang đó. `Approval.service` có thể tái xuất hàm cũ cho các caller đang dùng. `a1_queries.py` chỉ dựng/đọc DTO plan và snapshot A1 qua hợp đồng công khai của Planning và repository nội bộ Approval. Như vậy đường đọc A1 khi xác minh assessment ở A2 không quay lại phần điều phối A2. Để thay import trực tiếp `find_current_plan`, Planning công bố reader trả `PlanResponse` từ biểu diễn đã lưu trong transaction caller. Không dùng `PlanView` đã materialize lại câu hỏi/query ở `PlanningService.get_current_plan()`, vì đổi dạng JSON của plan legacy có thể làm lệch hash A1. Kiểm hash snapshot A1 cũ qua test baseline trước và sau thay đổi. [Quy tắc module](module.md), [Phần đọc assessment của Gap Check](reading-gapcheck.md)

## 3. Chốt assessment hiện hành và bảo vệ cổng A2

### 3.1. Public validator cho các module tiêu thụ

1. Dưới `db.begin()` và run lock, lấy run theo `caller_id`, kiểm `RunStatus.SEARCHING`, plan ID/version đã qua A1 và đọc assessment mới nhất của đúng plan. Nếu graph truyền `expected_assessment_id`, yêu cầu nó trùng hàng hiện hành. Một `proceed` cũ hoặc assessment thuộc plan khác không được dùng để mở A2 mới.
2. Với assessment workflow, đọc `workflow_context` và `search_iteration`. Dùng cùng hàm dựng đầu vào/fingerprint đã viết cho Gap Check, qua public contract đọc Search/Reading trong transaction đang có. So sánh với giá trị đã lưu. Kiểm đúng cặp `candidate_id` và `screening_decision_id`, batch Reading hiện hành, evidence ID/hash, plan/version và cổng Search/Reading. Ví dụ `include v1 → include v2` làm context cũ hết hiệu lực dù quyết định vẫn là `include`. Với Report draft, áp dụng cùng kiểm tra trước cả khi draft không có evidence.
3. Gộp phần kiểm thành public helper ví dụ `require_current_workflow_assessment()` cho A2 và Report. Giữ `read_latest_assessment()` là đường đọc DTO thuần dữ liệu. Validator tái sử dụng hàm fingerprint của Gap và không tạo thêm assessment, không gọi provider. Sau khi tách đường A1 read ở mục 2, module Gap có thể tự đọc đầu vào được phép mà không quay về use case A2. Mỗi public helper nêu rõ session/transaction do ai sở hữu. Phần đọc trong transaction caller không gọi `db.begin()` lần nữa.
4. Với hàng thủ công/cũ không có metadata, giữ đường kiểm đã có: plan A1 hiện hành, assessment mới nhất, action đúng, evidence thật thuộc run/plan/version, latest `include` khi tạo A2. Cho `Report` kiểm `include` hiện hành cho evidence draft qua public Screening service. Tập evidence rỗng của draft cũ vẫn hợp lệ. Workflow tự động yêu cầu metadata Gap đã tính. Lưu và trả timeline cũ theo ID/version, kể cả khi context hiện tại thay đổi.

### 3.2. Tạo snapshot và chờ quyết định

Mở rộng `get_or_create_a2()` để nhận `expected_assessment_id` và plan/version từ graph. Cho HTTP `POST /approvals/a2` gọi cùng use case, với lựa chọn “lấy assessment mới nhất” dành cho API hiện tại. `module_Approval/evidence.py` dùng validator trước khi dựng payload. Yêu cầu assessment `proceed`, danh sách evidence không rỗng và mọi trích dẫn được định danh rõ trong snapshot. Giữ các phần payload mà người duyệt đang đọc.

Chốt DTO nội bộ cho bước workflow với `outcome`, `approval_id`, `snapshot_id`, `plan_id`, `assessment_id` và `decision_reason`. `GateView` hiện chưa có ID assessment hay lý do. Thêm DTO dành riêng cho A2 để giữ caller A1 tương thích. Cùng use case dưới khóa run đọc `find_decision()` cho request đã quyết định, kiểm decision/status khớp nhau và ánh xạ reason. Với `approved`, chỉ trả outcome cho workflow sau khi xác nhận có quyết định `approve` đúng request. HTTP tiếp tục serialize `ApprovalResponse`, còn workflow nhận DTO nội bộ từ cùng kết quả use case. Tách phần dùng chung nhận session hiện hành để mỗi điểm vào quản lý đúng một transaction.

| Phần snapshot | Dữ liệu và kiểm tra |
| --- | --- |
| `assessment` | Hàng hiện hành, gồm ID, plan, policy outcome qua DTO, coverage, budget, lý do và danh sách evidence đã chọn. |
| `evidence` | Bản sao từng evidence đúng plan/version và hash, gồm excerpt, locator, nguồn, paper ID và verification status. Thứ tự ổn định cho cùng một assessment. |
| `screening_decision_ids` | Map candidate ID → quyết định đang được dùng. Với workflow lấy từ context đã được xác thực, rồi đối chiếu với Reading hiện hành. |
| `workflow_context` cho snapshot mới của workflow | Có version payload, `gap_input_fingerprint`, `search_iteration`, mapping câu hỏi con và giới hạn như `contradiction_review="not_evaluated"`. Dùng trường cho người duyệt và provenance, giữ nguyên JSON của snapshot đã lưu. |

1. Tái sử dụng `content_hash()` và khóa run. Cùng run/version, nội dung và assessment cho cùng digest. Repository tìm request A2 theo **digest của snapshot hợp lệ hiện tại**. Không lấy một request chỉ vì nó là request “mới nhất” theo thời điểm. Request `pending` đúng digest được dùng lại. `approved`, `revision_requested`, `rejected` đúng digest được trả theo kết quả thực đã ghi. Request `superseded` nằm ngoài tập tái sử dụng.
2. Khi assessment mới thực sự tạo digest mới, đánh dấu request pending cũ `superseded` và tạo snapshot/request mới trong cùng transaction. Baseline có unique pending `(run_id, gate)`, unique `snapshot_id` trên request và unique `approval_request_id` trên decision. Giữ các ràng buộc này và kiểm khả năng xử lý cạnh tranh bằng hai kết nối PostgreSQL.
3. Giữ đường dựng payload legacy cho assessment thủ công. Snapshot cũ được xác định hiệu lực theo schema/payload cũ, với kiểm tra hash theo đúng dữ liệu đã lưu. Trường mới chỉ xuất hiện trong payload workflow có version đã định. Nếu có thay đổi schema payload workflow sau này, dùng serializer theo version thay vì tính hash lịch sử bằng format mới.
4. Reviewer đọc `GET /api/v1/runs/{run_id}/approvals?gate=A2`, chọn hàng cùng `approval_id` và xem `snapshot.payload`. Gửi `POST /api/v1/approvals/{approval_id}/decision` với đúng `snapshot_id`. Lớp owner hiện lấy từ `get_caller_id()` và đọc run qua `runs.get_run()`. Mốc này dùng cùng cơ chế danh tính local hiện có. Cài reviewer nhiều vai trò là công việc thay đổi auth riêng.

Ví dụ request của người duyệt theo schema hiện tại.

```json
{
  "snapshot_id": "12345678-1234-4234-8234-1234567890ab",
  "decision": "approve"
}
```

`request_revision` và `reject` cần `reason`. `submit_decision()` kiểm ID snapshot, owner và hiệu lực rồi ghi quyết định. Gửi lại cùng actor/quyết định/lý do có thể trả bản ghi đã lưu theo hợp đồng hiện có, kể cả khi request đã được quyết định trước lúc context thay đổi. Khi resume, workflow luôn kiểm lại snapshot hiện hành và quyết định `approve`; phản hồi replay của API quyết định không mở khóa Synthesis. `ApprovalResponse.is_current` ở API hiện biểu thị yêu cầu **đang pending và còn hiệu lực**. Dùng `GateView.outcome` từ service và `get_approved_snapshot()` để xác thực snapshot đã duyệt.

### 3.3. Hành vi của A2 khi resume

| Trạng thái dữ liệu | Hành động |
| --- | --- |
| Chưa có A2 cho assessment `proceed` hiện hành | Tạo đúng một yêu cầu rồi kết thúc lượt với `waiting_a2`. |
| `pending` và snapshot hợp lệ | Trả cùng `approval_id`/`snapshot_id`, kết thúc lượt. |
| `approved` và decision là `approve` cho snapshot hợp lệ | Truyền đúng `snapshot_id` cho Synthesis. Kiểm thêm quyết định trong transaction Synthesis, dù bước A2 vừa kiểm. |
| `revision_requested` của snapshot hiện hành | Trả `a2_revision_requested`, lý do từ decision và các ID. Gói vòng phản hồi sẽ ghi yêu cầu bổ sung, xử lý budget và tạo assessment mới có thay đổi dữ liệu trước khi mở A2 mới. |
| `rejected` của snapshot hiện hành | Trả `a2_rejected`. Giữ quyết định và không mở lại cùng snapshot. |
| Snapshot stale hoặc handoff chuyển sang assessment khác | Trả `a2_stale` hoặc `gap_assessment_superseded` nếu bước đang cầm ID cũ. Lượt mới dựng lại từ Gap/Reading. Chỉ mở A2 cho assessment mới đã hợp lệ. |

## 4. Nối Synthesis từ snapshot đã được duyệt

1. `ServiceSteps.synthesize()` mở session đồng bộ trong threadpool và gọi `synthesis.create_findings()` với `FindingsCreate(evidence_snapshot_id=...)`. Workflow dùng nhánh mặc định của service: mỗi excerpt được duyệt tạo một finding trích nguyên văn và trỏ về evidence ID. Node không cần gọi LLM trong mốc này. Synthesis đọc DTO `ApprovedEvidenceSnapshot` có `id`, `plan_id`, `evidence` từ Approval. Giữ phần diễn giải riêng theo hợp đồng API hiện có.
2. Trong `create_findings()`, giữ kiểm owner/run lock, gọi lại `get_approved_snapshot()` với đúng ID đã bàn giao. `verify_claim()` xác nhận mỗi `extracted_result` trùng nguyên văn excerpt của các ID được dẫn. Xác thực danh sách evidence không rỗng, ID thuộc snapshot và reject claims dùng ID ngoài tập. Với cùng snapshot, nếu dữ liệu findings trùng, dùng lại `ResearchFindings.id`. Nếu người dùng đã tạo một bộ findings khác qua API thủ công cho snapshot đó, báo `synthesis_findings_conflict` và giữ bộ đã lưu. Người vận hành có thể tạo Report từ finding set thủ công hiện hành qua API nếu nó vẫn đáp ứng A2. Workflow MVP dùng kết quả mặc định và tránh tự chọn một cấu hình khác với đầu vào của lượt chạy.
3. Dùng `ResearchFindings.id` làm `finding_id` truyền cho Report. Đó là ID của **cả tập findings**, các mục con hiện nằm trong JSON `findings`. Synthesis công bố reader định kiểu, ví dụ `get_current_findings(db, caller_id=..., run_id=..., finding_id=..., expected_snapshot_id=...)`. Hàm kiểm đúng run/plan/snapshot và xác nhận A2 lại. Report gọi trong transaction của chính Report. Tách phần đọc dùng chung với `list_findings()` để giữ cách đánh dấu `current` và `stale` nhất quán.
4. `interpretation` có thể xuất hiện trong API thủ công và được gắn `interpretation_status="unverified"`. Dữ liệu kiểm chứng ở mốc này là excerpt nguyên văn và provenance. Khi serialize findings cho nội dung Report, giữ `exclude_computed_fields=True` giống code hiện tại để tránh ghi trường tính toán vào JSON được validate bằng DTO strict. Khi đọc qua API, DTO lại xuất trường tính toán như cũ. [Synthesis service](../backend/app/module_synthesis/service.py), [Synthesis schemas](../backend/app/module_synthesis/schemas.py)

## 5. Nối Report và quản lý version

### 5.1. Hợp đồng service và dữ liệu đầu ra

Mở rộng `create_report()` với ràng buộc nội bộ tùy chọn `expected_assessment_id` và `expected_snapshot_id`. `ReportCreate` cho HTTP giữ hành vi hiện tại. `ServiceSteps` truyền kỳ vọng khi chạy từ workflow. Sau khi khóa run, Report gọi public reader Gap để lấy assessment hiện hành, gọi validator ở mục 3 nếu assessment do workflow sinh, rồi xử lý theo loại report.

| Phần | `draft` | `reviewed` |
| --- | --- | --- |
| Điều kiện | Assessment hiện hành `create_draft`. `finding_id=None`, `evidence_snapshot_id=None`. | Assessment hiện hành `proceed`. Finding set hiện hành thuộc đúng snapshot A2 đã duyệt và snapshot gắn với đúng assessment. |
| `content` | `gap_assessment_id`, `evidence_snapshot_id=null` và `findings=[]`. | `gap_assessment_id`, `evidence_snapshot_id` và findings từ `finding_id` được chọn. |
| `references` | Evidence còn hợp lệ mà assessment đã giữ, có thể là danh sách rỗng. Dùng public Reading reader và so đúng context; luồng thủ công kiểm quyền/plan và latest `include` cho từng evidence được trích. | Chỉ các evidence ID do findings dẫn và nằm trong snapshot đã duyệt. Dựng references từ provenance đã chốt trong snapshot. |
| `limitations` | Reason, thiếu evidence, nguồn lỗi hoặc thiếu toàn văn, và thông tin draft chưa duyệt A2. | Reason và giới hạn nguồn từ Gap, giới hạn đối chiếu mâu thuẫn nếu chưa đánh giá, phạm vi duyệt A2 và nhãn diễn giải `unverified` khi áp dụng. |

Một `Reference` giữ `evidence_id`, `paper_id`, `source_url`, `source_version`, `source_hash` và `locator`. JATS giữ `paragraph`/section, PDF giữ `page`. Báo cáo đọc lại đúng kiểu JSON hiện hữu. Dùng phiên bản nguồn đã chốt trong snapshot đã duyệt khi ghi `reviewed`. Khi approval/evidence thay đổi giữa Synthesis và Report, transaction Report từ chối và giữ finding set như lịch sử. `GET /report?version=...` tiếp tục đọc lịch sử kể cả khi phiên bản đó không còn đại diện cho evidence hiện hành. `GET /report` hiện trả version mới nhất đã lưu, không phải phép xác thực lại A2.

Để liên kết chính xác, cung cấp hàm đọc metadata snapshot đã duyệt trong Approval, trả `assessment_id`, `plan_id`, `snapshot_id` và reference DTO định kiểu từ cùng logic kiểm snapshot mà `get_approved_snapshot()` sử dụng. Dùng trong transaction Report với `expected_snapshot_id` của finding set. Giữ `ApprovedEvidenceSnapshot` hiện hành cho Synthesis, giữ test equality và tránh thêm trường không dùng cho việc kiểm claim. Report lấy provenance qua DTO của Approval, repo Approval giữ quyền đọc bảng snapshot.

### 5.2. Giao dịch, replay và dữ liệu lịch sử

- **A2:** dùng cùng transaction để supersede request cũ nếu cần và ghi request/snapshot mới. Replay kể cả sau commit mà runner mất phản hồi đọc lại request qua digest và snapshot hiện hành.
- **Synthesis:** dùng unique `research_findings.evidence_snapshot_id`. Giữ kiểm claim, so dữ liệu và ghi trong cùng transaction. Resume có thể gọi service lần nữa với đúng snapshot để nhận cùng `finding_id`.
- **Report:** giữ unique `(run_id, version)` và điều kiện `draft`/`reviewed` theo `finding_id`. So với báo cáo mới nhất từ cùng run dưới run lock. Tái sử dụng row mới nhất nếu nội dung, tham chiếu, giới hạn và ID đầu vào khớp. Workflow trả cùng phiên bản khi đầu vào không thay đổi. Nếu báo cáo mới nhất đã được chỉnh qua API thủ công nhưng vẫn cùng assessment/snapshot/findings, workflow trả `report_conflict` khi nội dung khác; giữ phiên bản thủ công. Nếu ràng buộc đầu vào hiện hành thực sự đổi qua assessment/snapshot mới, tạo version mới. Luồng HTTP giữ hành vi tạo phiên bản như hiện tại khi payload hợp lệ có thay đổi.
- **Giữa các node:** mỗi bước commit riêng. Báo cáo lỗi sau khi findings đã commit thì retry lấy lại findings cũ nếu snapshot vẫn hiện hành. Khi snapshot stale, Synthesis readback đánh dấu finding set `stale`, Report mới dừng, lịch sử lúc trước vẫn còn.

Dùng các bảng và ràng buộc hiện có của Approval, Synthesis và Report cho mốc này. Migration metadata ở Reading/Gap Check là đầu vào. Nếu phát hiện cần khóa mới hoặc index bổ sung qua ca cạnh tranh/performance, thiết kế revision riêng và kiểm nâng cấp schema có dữ liệu. Với A2, `state_version` được lưu và so sánh riêng bên cạnh digest của payload. Fingerprint Gap đã đề xuất chứa `state_version`, nên payload A2 workflow có liên hệ với version đó qua `gap_input_fingerprint`. Giữ run ở `SEARCHING` trong luồng hiện hành. Trạng thái chờ/hoàn thành nằm ở kết quả workflow, với report đã commit là artifact hoàn tất. Ghi `RunStatus` mới hoặc thêm event kết thúc cần use case riêng trong Runs và test snapshot với state version mới.

## 6. Cách nối LangGraph và resume từ DB

1. Trong `workflow/state.py`, tái sử dụng `evidence_snapshot_id` hiện có và thêm `a2_outcome`, `a2_approval_id`, `finding_id`, `report_id`, `report_version`, `report_status` và `workflow_outcome`. Tách các trường A2 khỏi `approval_id` và `snapshot_id` đang dùng cho A1. `gap_assessment_id` được bổ sung ở bước Gap. Dùng `NotRequired` cho các trường chỉ có sau một node. Lưu `a2_decision_reason` khi có quyết định, `stop_reason` và mã lỗi theo node để bên gọi biết lý do kết thúc.
2. Trong `workflow/nodes.py` và `steps.py`, thêm `ensure_a2()`, `synthesize()` và `write_report()` vào `Steps`/`ServiceSteps`. Node nhận DTO của bước trước, gọi một public use case và trả ID/trạng thái. Threadpool bọc lời gọi DB đồng bộ, session tạo/đóng trong cùng lần gọi. Workflow không mở chung transaction qua nhiều node hay giữ khóa DB trong thời gian reviewer chờ.
3. Trong `transitions.py` và `graph.py`, thêm cạnh `gap_check.proceed → a2_gate`, `gap_check.create_draft → report_draft`, `a2_gate.approved → synthesis → report_reviewed`. `pending` đi `END` với `waiting_a2`. `revision_requested`, `rejected`, `stale` và lỗi đi qua `stop` với mã đúng nguyên nhân. Đường `return_to_search`/`return_to_a1` thực thi theo mốc vòng phản hồi nếu đã lắp, hoặc kết thúc có thông tin hành động đang chờ. Report node kết thúc lượt sau khi xác nhận nhận được ID đã commit.
4. Resume MVP dùng lại `START → reading` từ tiến độ PostgreSQL và gọi lại Gap để tìm đúng assessment hiện hành theo fingerprint. Khi batch còn hiệu lực, Reading trả lại kết quả đã lưu và không gọi provider. Gap trả lại assessment đã lưu, rồi node A2 đọc đúng request hiện hành qua digest. Có thể nhận approval đã commit trước lúc runner mới bắt đầu. Nếu report trước đã commit, gọi lại service theo input hiện hành rồi nhận cùng report ID/version. Cách này dùng các điểm vào hiện tại và chỉ thêm nhánh resume riêng cho A2/Report nếu trace chạy thực tế cho thấy cần tránh các lần đọc DB lặp.
5. Nếu resume thấy plan/A1 thay đổi, `derive_entry()` xử lý luồng A1/Search hiện hành. Nếu quyết định Screening thay đổi hoặc có evidence mới được Reading ghi, chạy lại phần còn thiếu, để Gap chốt assessment mới hợp lệ. Khi đang cầm `gap_assessment_id`, `snapshot_id` hoặc `finding_id` cũ mà dữ liệu đổi giữa hai node, service của node sau chặn thay vì tự thay ID không thông báo.

Ví dụ node Report reviewed sau khi chốt DTO của `Steps`.

```python
async def report_reviewed(state: WorkflowState) -> dict:
    result = await steps.write_report(
        state["run_id"],
        actor_id=actor_id,
        expected_assessment_id=state["gap_assessment_id"],
        expected_snapshot_id=state["evidence_snapshot_id"],
        finding_id=state["finding_id"],
        status="reviewed",
    )
    return {
        "stage": RunStage.REPORT,
        "workflow_outcome": result.outcome,
        "report_id": result.report_id,
        "report_version": result.version,
        "report_status": result.status,
        "report_error_code": result.error_code,
    }
```

`result.outcome` phân biệt `completed`, `blocked`, `failed`; ID và version là `None` nếu chưa commit report. Dùng `ReportStatus` cho trường `status` của artifact sau khi có report. Phản hồi chờ A2 hoặc lỗi không điền một `report_id` giả. Các lỗi kỹ thuật cần log `run_id`, plan/version, `assessment_id`, `snapshot_id`, `finding_id` khi có, kèm mã lỗi. Tránh ghi toàn bộ payload evidence hoặc thông tin xác thực vào log.

## 7. Kiểm thử theo từng module rồi mới nghiệm thu workflow

| Lớp | Trường hợp bắt buộc |
| --- | --- |
| Hợp đồng Gap → A2 | Đúng/sai plan, owner, assessment ID và action. `proceed` rỗng, stale fingerprint, evidence bị đổi batch, `include → exclude` và `include v1 → include v2`. Case Screening đổi quyết định sau khi Gap commit nhưng trước khi A2 mở phải bị chặn. |
| Approval domain/public service | Digest ổn định với snapshot như nhau, stale khi evidence/hash/quyết định đổi, đúng snapshot mới duyệt, quyết định `approve`/`request_revision`/`reject` và replay đúng payload. Ca legacy chứng minh snapshot A1/A2 hiện hành trước migration metadata vẫn đọc/duyệt theo contract cũ. |
| PostgreSQL Approval | Tạo request/snapshot thành công, đọc lại bằng session mới. Gọi đồng thời cùng run chỉ có một pending hợp lệ. Ép ghi request lỗi sau khi đổi pending cũ, xác nhận rollback giữ trạng thái ban đầu. Kiểm một decision mỗi request. |
| Synthesis | A2 pending, sai snapshot, rejected/revision/stale đều từ chối. Claim khác excerpt, ID ngoài snapshot và ID rỗng bị chặn. Ghi và đọc cùng `finding_id` khi replay. Reading/Screening đổi sau khi tạo findings thì GET trả `stale` và Report chặn. |
| Report | `draft` hợp lệ với evidence hiện hành và cả ca rỗng. `reviewed` đúng assessment/snapshot/finding IDs. Reject stale Gap, stale finding set, refs sai scope, A2 còn pending và cạnh tranh cấp version. Validate JSON raw trước Pydantic: version là int, ID là chuỗi UUID, mảng `findings`/`references`/`limitations`, `source_hash` và `locator` đúng shape. |
| Replay sau lỗi | Tái tạo graph sau commit A2, findings và từng loại Report. Kỳ vọng các ID/version cũ. Lỗi ở Report sau khi findings commit giữ findings hợp lệ. Đổi context giữa các transaction phải chặn đúng bước, không dùng report ở scope cũ làm kết quả lượt mới. |
| Graph bằng `FakeSteps` | A2 pending dừng trước Synthesis. `approve` mới gọi Synthesis. `draft` bỏ qua A2/Synthesis. `revision_requested`, `rejected` và `stale` có mã riêng. Report chỉ trả `completed` sau khi service trả ID/version thật. |
| API đã tồn tại | `POST` A2/Synthesis/Report `201` khi tạo, `200` khi replay. Quyết định hợp lệ `200`. `404` khi khác owner hoặc version không tồn tại. `409` khi sai trạng thái, stale, sai snapshot hoặc claim không khớp. `422` với `evidence_ids=[]` trong finding HTTP, `reviewed` thiếu `finding_id`, `request_revision` thiếu `reason`, UUID sai định dạng hay trường `interpretation_status` do caller gửi. |

### Hai kịch bản chạy qua điểm vào thực tế

**Nhánh reviewed.** Tạo run, chạy `run_workflow()`, duyệt A1. Fixture Reading đủ coverage để Gap tạo `proceed`. Lượt gọi tiếp theo trả `waiting_a2`. Kiểm `GET /api/v1/runs/{run_id}/approvals?gate=A2` và payload chứa đúng assessment ID, evidence IDs, provenance và `screening_decision_ids` theo candidate. Gọi API tạo findings trong lúc pending và kiểm `409`. Gửi decision `approve`, xác nhận ID request và trạng thái từ phản hồi API quyết định, rồi dựng `ServiceSteps` và graph mới. Kiểm `GET /api/v1/runs/{run_id}/synthesis/findings` và `GET /api/v1/runs/{run_id}/report?version={version}`. Đối chiếu chuỗi run → plan A1 → assessment → snapshot A2 → finding set → report version bằng session mới. Chạy lại và kiểm cùng `finding_id`, `report_id`, version và số lần gọi provider/LLM không tăng.

**Nhánh draft.** Tạo run độc lập có coverage thiếu và hết ngân sách, hoặc tập include rỗng đã xử lý xong. Gọi workflow tới `status="draft"`. Kiểm không có A2 mới và không có finding set. Report có đúng assessment ID, `evidence_snapshot_id=null`, giới hạn nguồn/coverage và tham chiếu phù hợp. Dựng graph mới, xác nhận report version giữ nguyên. Kịch bản stale bổ sung có thể thay đổi quyết định `include` sau lúc Gap trả kết quả, rồi chạy trực tiếp API `/approvals/a2` hoặc `/report` để xác nhận guard dùng chung với workflow.

Test B6 dùng một connection PostgreSQL với outer transaction và savepoint ở từng request. Dùng fixture đó cho hồi quy HTTP/readback trong cùng kịch bản. Test hai kết nối thật, chạy lại sau commit hoặc cạnh tranh khi reviewer duyệt cần dữ liệu đã commit ở DB/schema kiểm thử riêng. Dùng fixture nguồn cố định để kiểm quy tắc, sau đó chạy một lượt với nguồn thật và LLM Reading/Planning khi có cấu hình. Ghi `run_id`, `approval_id`, `snapshot_id`, `assessment_id`, finding set ID, report ID/version, nguồn đã gọi và lỗi thực tế. Kết quả fixture và kết quả chạy nguồn thật báo riêng. [Test tích hợp hiện hành](../backend/tests/integration/test_runs_api.py)

Lệnh dự kiến sau khi triển khai. Đặt `DATABASE_URL` của PostgreSQL kiểm thử trước khi chạy migration.

```powershell
Set-Location backend
uv run alembic heads
uv run alembic upgrade head
uv run alembic current
uv run pytest tests/integration/test_runs_api.py -k 'workflow or reading or gap_check or approval' -q
uv run pytest -q
```

## 8. Trình tự giao việc và điều kiện đóng mốc

| Gói | File chính | Điều kiện chuyển bước |
| --- | --- | --- |
| 1. Đọc assessment và làm chắc A2 | `module_Gap_Check/queries.py`, public validator, `module_Approval/a1_queries.py`, `evidence.py`, `service.py` | Không còn import repo Gap từ A2. Hành vi A1/snapshot legacy giữ qua hồi quy. A2 dùng đúng assessment, quyết định, digest và replay IDs. |
| 2. Nối Synthesis | `module_synthesis/service.py`, `domain.py`, DTO nội bộ | `verify_claim()` giữ đúng hợp đồng. `get_current_findings()` đọc đúng ID/snapshot và chặn stale. Synthesis đã commit có thể resume. |
| 3. Nối Report | `module_report/service.py`, `domain.py`, `schemas.py` khi cần DTO nội bộ | `draft`/`reviewed` đọc lại được, refs và giới hạn đúng, version tăng khi scope mới và replay không tăng version. Có kiểm stale qua API hiện hữu. |
| 4. Nối graph và nghiệm thu | `workflow/state.py`, `transitions.py`, `nodes.py`, `steps.py`, `graph.py`, test backend | Chạy hai nhánh ở mục 7 từ điểm vào thật, dừng A2 rồi resume qua DB. Ghi kết quả từng nhánh, SHA đã kiểm, schema revision và các ca nguồn thật chưa xác minh. |

- [x] A2 chỉ mở từ `proceed` còn hiệu lực, reviewer duyệt đúng snapshot và runner kiểm lại quyết định khi resume.
- [x] Synthesis dùng excerpt đã duyệt, kiểm membership và nguyên văn, và có readback của finding set hiện hành/stale.
- [x] Report dùng đúng assessment, snapshot/finding set nếu là reviewed, và giữ provenance, giới hạn và lịch sử version.
- [x] Schema/DB constraints, rollback, replay và kiểu JSON qua router thật đã được kiểm theo từng module.
- [x] Workflow kết thúc với report ID/version có thật hoặc dừng ở trạng thái chờ/lỗi truy vết được.

### Kiểm chứng ngày 2026-12-14

Thay đổi nằm trong working tree trên commit nền `375f237`. Database kiểm thử riêng `deep_research_gap_a2_test` đã nâng lên Alembic `6c392e18bc34` (head). Mốc này dùng schema hiện có.

| Kịch bản | Kết quả trên PostgreSQL |
| --- | --- |
| `proceed` → A2 → `reviewed` | Lượt đầu dừng ở `waiting_a2`. API trả 409 khi yêu cầu tạo findings trong lúc A2 còn pending. Sau khi duyệt đúng snapshot, graph mới lấy lại A2 từ DB, ghi findings và report. Test gây lỗi ở Report sau khi ghi findings rồi xác nhận lần thử lại trả cùng `finding_id`. |
| `create_draft` | API trả draft với đúng assessment và tham chiếu. Không phát sinh yêu cầu A2 hay tập findings trong run draft. Khi assessment mới có tập evidence rỗng, workflow tạo draft version mới và report cũ vẫn đọc được theo version. |
| Phạm vi và replay | Hai nhánh giữ cùng report ID/version khi chạy lại với cùng đầu vào. Workflow trả `report_conflict` nếu API đã ghi thay đổi cùng phạm vi. Quyết định Screening include mới thay thế include cũ làm mất hiệu lực assessment. |
| Giao dịch và tương thích | Hai kết nối PostgreSQL đồng thời lấy cùng A2 và cùng report version. Lỗi tạo snapshot mới rollback cập nhật supersede của yêu cầu cũ. Snapshot workflow đời trước vẫn đọc và duyệt với digest gốc khi Gap còn hiệu lực. |

Các ID dưới đây lấy từ hai lượt fixture đi qua `run_workflow()` và router API. Test rollback dữ liệu khi kết thúc.

| Artifact | Nhánh reviewed | Nhánh draft |
| --- | --- | --- |
| Run | `7fd6d6ac-e9d4-4119-aa9d-d08afd0977bd` | `b850600b-e66a-4068-b5b2-9a3fdc4c02ea` |
| Yêu cầu A1 | `6989d325-19d6-407b-852f-6b1719405d94` | `5f2ee2ca-1528-4d3f-b298-ab21556665c4` |
| Gap assessment | `c7056706-f19f-4e9f-942d-32850cb08124` | `b2f7500e-b252-4fb6-893a-8512dbc7ce65` |
| Yêu cầu A2 | `ce859a64-2278-46b6-be7e-6dd5c35152cd` | — |
| Snapshot A2 | `86119eb3-5df8-4cdd-86bf-32838c104bd7` | — |
| Finding set | `179bb13d-dbd0-403e-aca4-a9b28fd4b189` | — |
| Report version 1 | `a1cf7c93-33ec-4700-9521-c19421061c28` | `f201a45d-6a58-4c74-af09-335fdd815b14` |

Bộ kiểm thử cuối cùng chạy bằng `python -m pytest -q` từ `backend/` với Python trong `.venv` và database kiểm thử riêng. Kết quả **127 test và 30 subtest đạt**. Hai kịch bản fixture ở trên cũng chạy riêng qua `test_runs_api.py -k workflow_gap_check` và cả hai đều đạt.

### Lượt chạy với nguồn và LLM thật

- Run `b0134cc3-4113-4c7f-8f01-d97d1b15aa83` kiểm tra một câu hỏi kỹ thuật về cơ chế attention trong bài *Attention Is All You Need*. Groq sinh plan `68909f8c-dde3-43d9-9418-749f8a8789df`. Duyệt A1 cho mục đích kiểm thử qua yêu cầu `1cb75ff5-88ca-474b-a668-58a927350780` và snapshot `7cb80e63-bd03-435a-b70a-885003d5b883`.
- Europe PMC và arXiv đều có lượt Search thành công. Run cũng gặp `timeout` và arXiv trả `rate_limited`. Sau khi chạy tiếp từ DB, Search trả `partial`.
- Lần tiếp tục cuối dừng ở Screening với `screening_failed`. Log ghi `proposal_rejected` ở một số candidate và `llm_rate_limited` từ Groq. Lượt này chưa tới Reading hoặc tạo assessment, A2, findings hay report. Kiểm chứng với nguồn thật cho chuỗi Gap Check → A2 → Report vẫn còn mở.

#### Tiếp tục run sau khi cấu hình ba key Groq

- Tiếp tục cùng run `b0134cc3-4113-4c7f-8f01-d97d1b15aa83` từ PostgreSQL qua `ServiceSteps.from_groq()`. Search giữ trạng thái `partial`. Screening dùng `GROQ_API_KEY2` và xử lý 96 candidate còn thiếu quyết định trong tổng số 100.
- Lượt đầu giãn cách 2,5 giây vẫn gặp HTTP 429. Sau các lần thử theo `Retry-After`, PostgreSQL có thêm hai quyết định Screening. Lượt tiếp dùng khoảng cách tối thiểu 4 giây và chờ theo thông tin hạn mức token Groq trả về. Hai vòng hoàn tất không ghi nhận 429, nhưng một số kết quả HTTP 200 bị Screening từ chối với `proposal_rejected`.
- PostgreSQL ghi nhận **74/100 candidate đã có quyết định, 26 candidate còn chờ**. Dừng vòng thử bổ sung vì các lỗi proposal tiếp tục lặp lại. Đọc lại DB xác nhận chưa có Reading evidence, Gap assessment, yêu cầu A2, tập findings hay report cho run này.

#### Chạy lại với prompt `screening.v2`

- Tiếp tục cùng run từ 26 candidate còn chờ. Groq và prompt mới xử lý đủ 26 candidate, gồm 10 `exclude`, 15 `uncertain` và 1 `include`. PostgreSQL xác nhận **100/100 candidate đã có quyết định**. Workflow trả `screening_status="completed"` và chuyển sang Reading.
- Reading lưu thành công một kết quả với hai trích đoạn đã kiểm tra nguồn. Sau đó, workflow dừng ở candidate `0399813c-e488-4bff-a305-1c0788e5987b` với `reading_failed` và `llm_request_too_large`. Candidate là bài *Attention Is All You Need for Chinese Word Segmentation* (arXiv:1910.14537).
- Tái hiện lỗi trên PDF thật bằng cách chạy riêng bước chia đầu vào, trước lời gọi Groq. Đoạn `p3` dài 4.741 byte. Khi đưa nguyên đoạn vào cùng prompt, schema và ngữ cảnh Reading, yêu cầu vượt mức 6.500 byte. Sau lỗi, DB còn 65 candidate chờ Reading và chưa có Gap assessment, A2, tập findings hay report.

#### Kiểm chứng chia đoạn PDF trong Reading

- Reading giữ nguyên trang PDF làm vị trí truy vết. Khi chuẩn bị đầu vào cho Groq, backend chia trang thành đoạn nhỏ theo ngắt đoạn, câu hoặc từ khi có thể. Mỗi lô được tính theo byte UTF-8, bao gồm prompt và schema.
- Với PDF arXiv:1910.14537 của candidate `0399813c-e488-4bff-a305-1c0788e5987b`, 11 trang tạo 33 đoạn và 14 lô đầu vào. Trang 3 tách thành 3 đoạn. Lô lớn nhất là **6.335 byte** dưới ngưỡng **6.500 byte**. Lỗi `llm_request_too_large` trước đây không tái hiện trong hai lượt thử.
- Hai lượt đọc lại tài liệu dừng ở kiểm tra trích dẫn `ProposalRejected`. Lần thử có ghi chi tiết xác nhận Groq gửi trích dẫn không khớp nguyên văn với đoạn `p3-part-3`. Giao dịch chưa lưu kết quả hoặc evidence mới cho candidate này.
- Bộ kiểm thử PostgreSQL đạt **131 test và 30 subtest**, gồm kiểm tra đoạn PDF dài, văn bản Unicode, ngân sách yêu cầu và ánh xạ trích dẫn về trang gốc.

#### Kiểm chứng Reading chọn ID đoạn nguồn

- Prompt `reading.v5` yêu cầu Groq chọn từ một đến ba ID đoạn liên tiếp trong cùng passage và chỉ định câu hỏi con. Backend kiểm các ID theo đúng lô đã gửi rồi cắt nguyên văn theo vị trí trong đoạn nguồn. Nếu ID sai hoặc các đoạn không liên tiếp, agent yêu cầu sửa một lần. Đề xuất vẫn sai làm Reading dừng; chỉ lưu thiếu evidence khi model trả kết quả hợp lệ.
- Đọc lại đúng PDF arXiv:1910.14537 của candidate `0399813c-e488-4bff-a305-1c0788e5987b` bằng nguồn thật và Groq. Reading chia 11 trang thành 34 đoạn và 21 lô đầu vào, lô lớn nhất 6.481 byte theo phép tính có dự phòng prompt sửa phản hồi. Groq trả HTTP 200 cho cả 37 lượt gọi gồm đọc và đối chiếu giữa các trang.
- PostgreSQL ghi kết quả `3f6b8f57-7f5c-46be-b234-21ce474f916f` với trạng thái `completed` và 10 trích đoạn `source_verified` ở các trang 2, 3, 4, 5 và 9. Ví dụ trích đoạn trang 3 có ID `9fdec2b2-cfbe-442d-be27-65a14425bff2`. Kết quả xác nhận khớp trang nguồn. Lượt này kiểm thử riêng candidate từng gây lỗi.
- Bộ kiểm thử PostgreSQL đạt **132 test và 30 subtest**. Test bao gồm chọn nhiều đoạn liên tiếp, yêu cầu sửa ID sai, từ chối ID ngoài lô và đọc lại trích đoạn theo locator PDF.

#### Kiểm thử nguồn thật với đúng bài gốc arXiv:1706.03762

- Tạo run riêng `16cc6b56-dac3-49b3-a5a0-3c0b3e6978db` trong database kiểm thử. Groq tạo plan `b56b691b-2487-4933-99c2-c10681995dce` với một câu hỏi con và một truy vấn arXiv giới hạn ở bài gốc *Attention Is All You Need*. A1 `38cfe726-50c0-41f6-bd8b-d44fd23eb49f` được duyệt cho lượt kiểm thử kỹ thuật.
- Search gọi arXiv một lần thành công và trả đúng một candidate `1033edf1-93e2-4f18-bf9d-ea5388f9f17f`. Screening `screening.v2` lưu `include`. Reading `reading.v5` dùng PDF arXiv thật và Groq, lưu kết quả `24b102c2-c666-4d8e-9716-3ebfbdd75839` và 7 trích đoạn `source_verified` ở các trang 1, 2, 3, 4, 5 và 10. SHA-256 của PDF là `bdfaa68d8984f0dc02beaca527b76f207d99b666d31d1da728ee0728182df697`.
- Gap assessment `6d61549a-388c-4d22-bbf4-e7da11a19f12` có coverage `1.0` trên một câu hỏi con và action `proceed`. Đối chiếu mâu thuẫn vẫn là `not_evaluated`. Workflow dừng ở `waiting_a2`, với yêu cầu A2 `a6b975e5-9ef0-4f2d-ae47-ffe06b4c2ff3` và evidence snapshot `452f4170-3331-491c-840e-19c5e7338065`.
- Tạo runner mới và chạy lại từ PostgreSQL. Workflow trả cùng A2 và snapshot; bảng Search vẫn có đúng một attempt và Groq không nhận thêm yêu cầu. DB chưa có finding set hoặc report vì A2 đang pending.

#### Hoàn tất A2 → Synthesis → Report trên cùng run

- Sau khi người dùng duyệt snapshot `452f4170-3331-491c-840e-19c5e7338065`, API quyết định A2 trả HTTP 200 với decision ID `e8c7860f-7688-46eb-81b0-ef4488e1b0ee`, trạng thái `approved`.
- Runner mới tiếp tục từ PostgreSQL và trả `workflow_outcome="completed"`. Finding set `1073a868-92e8-4779-b879-2b50b5d143c3` và report `ede2fde7-0c71-4552-987b-8fb0b9332c93` phiên bản 1 (`reviewed`) đều đọc lại qua API với HTTP 200.
- Report có 7 findings nguyên văn khớp snapshot A2 và 7 tham chiếu có đúng URL, hash và locator ở các trang 1, 2, 3, 4, 5 và 10. Chạy lại với runner mới trả cùng ID findings và report/version, không tăng số lần Search hoặc gọi Groq.
- Lượt này xác minh nhánh `reviewed` với nguồn arXiv thật trong phạm vi một bài. Report ghi giới hạn `contradiction_review=not_evaluated`.
