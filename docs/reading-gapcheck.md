# Kế hoạch nối Reading với Gap Check

**Mốc đầu vào:** checkout tại `21f260f`, có workflow qua Screening. Kế hoạch này tiếp nối [Screening → Reading](screening-reading.md), nơi đề xuất lưu `ReadingResult`, liên kết evidence với kết quả Reading và lưu `subquestion_ids` đã kiểm tra. Các hợp đồng và thay đổi bên dưới là thiết kế triển khai.

## 1. Mục tiêu và điều kiện hoàn thành

Khi Reading trả `completed` hoặc `empty`, workflow gọi Gap Check để đánh giá **evidence đang có theo plan được A1 duyệt**. Gap Check đọc lại dữ liệu từ PostgreSQL, xác nhận mỗi kết quả Reading còn khớp quyết định Screening hiện hành, tính coverage và ngân sách, rồi commit một assessment có lý do và `next_action`. Graph trả `assessment_id` đã lưu để bước sau đọc lại.

Mốc đầu tiên theo kế hoạch tổng tự động tạo `proceed` hoặc `create_draft` bằng policy cố định. Hai hành động `return_to_search` và `return_to_a1` giữ trong hợp đồng và được triển khai tự động ở gói vòng phản hồi sau khi có Search theo mục tiêu và Planning revision. Giai đoạn này kết thúc tại quyết định Gap Check. Cách tạo A2, Synthesis và Report sẽ nối tiếp trong [Gap Check → A2 → Synthesis → Report](gapcheck-a2-synthesis-report.md). [Kế hoạch tích hợp và các mốc MA-02, MA-04](implement-agent..md)

Ví dụ, plan có `sq1` và `sq2`. Bài A `include` có hai trích dẫn khớp nguồn, đều liên kết `sq1`. Bài B `include` đã đọc nhưng không tìm thấy đoạn phù hợp. Bài C `exclude`. Coverage là `1 / 2 = 0.5`, câu hỏi còn thiếu là `sq2` và lý do thiếu của B được lưu riêng. Hai đoạn trích cho `sq1` chỉ đóng góp một câu hỏi đã có evidence. Nếu luồng chưa có Search bổ sung tự động hoặc đã hết ngân sách, Gap Check lưu `create_draft` cùng lý do cụ thể.

## 2. Codebase và quyền sở hữu dữ liệu

| Điểm đọc | Checkout hiện tại | Thay đổi dự kiến |
| --- | --- | --- |
| [Gap Check service](../backend/app/module_Gap_Check/service.py), [schemas](../backend/app/module_Gap_Check/schemas.py), [router](../backend/app/module_Gap_Check/router.py) | `record_assessment()` khóa run, xác thực plan hiện hành và ID evidence theo plan/version. Caller gửi coverage, ngân sách và hành động qua `AssessmentCreate`. `list_assessments()` đọc lịch sử theo plan version và số thứ tự assessment. | Thêm `assess_reading_results()` cho workflow. Dùng policy backend và kết quả Reading đã commit. Giữ HTTP DTO và hành vi ghi lịch sử của API hiện có. |
| [Gap Check domain](../backend/app/module_Gap_Check/domain.py), [models](../backend/app/module_Gap_Check/models.py), [repository](../backend/app/module_Gap_Check/repository.py) | Có bốn giá trị `NextAction`. `insert_assessment()` cấp `iteration` kế tiếp cho từng plan dưới khóa run. Unique `(plan_id, iteration)`. | Thêm policy thuần Python và metadata cho assessment do workflow sinh, gồm vòng Search, fingerprint và dữ liệu coverage. |
| [Reading service](../backend/app/module_Reading/service.py), [models](../backend/app/module_Reading/models.py), [repository](../backend/app/module_Reading/repository.py) | `list_evidence()` đọc lịch sử theo run. `record_agent_evidence()` ở phần stage kiểm `subquestion_ids` trong proposal, nhưng `EvidenceRecord` hiện chưa có trường này. | Dựa vào migration và contract của bước Screening → Reading. Công bố truy vấn bàn giao chỉ trả kết quả/evidence của quyết định hiện hành, trong transaction bên gọi. |
| [Planning domain](../backend/app/module_planning/domain.py), [Approval service](../backend/app/module_Approval/service.py) | `PlanSubquestion` có `id`, `text`. `PlanQuery` có `id`, `source`, `text` trong phần stage. Dữ liệu cũ có chuỗi. `get_approved_plan()` đọc bản plan khớp snapshot A1. | Dùng danh sách câu hỏi từ snapshot. Chỉ thêm liên kết query → câu hỏi con nếu mở Search bổ sung, qua schema/version A1. |
| [Search service](../backend/app/module_search/service.py), [Search domain](../backend/app/module_search/domain.py) | `get_search_progress()` dựng tiến độ theo plan/vòng, tự mở transaction. `execute_search()` nhận `iteration`, `expected_plan_id`, và có thể giới hạn `only` trong tập cặp nguồn/query đã duyệt. Tiến độ hiện mặc định tính trên toàn bộ tập cặp của plan. | Tái sử dụng `read_search_progress()` nhận transaction bên gọi đã đề xuất ở bước Reading. Khi mở Search theo mục tiêu, thống nhất tập cặp mà cả progress và execute sử dụng. |
| [Workflow steps](../backend/app/workflow/steps.py), [graph](../backend/app/workflow/graph.py), [nodes](../backend/app/workflow/nodes.py), [transitions](../backend/app/workflow/transitions.py) | `load_state()` hiện đặt `iteration=1`. Graph B6 dừng tại điểm vào Reading. | Sau khi có node Reading, nối `completed`/`empty` sang Gap Check. Trong mốc đầu dùng vòng Search hiện tại. Chỉ mở vòng mới khi có yêu cầu đã lưu và logic resume cho vòng đó. |
| [Approval A2](../backend/app/module_Approval/evidence.py), [Report service](../backend/app/module_report/service.py) | A2 đang đọc assessment mới nhất từ repository Gap Check, yêu cầu `proceed` và kiểm latest Screening là `include`. Report đọc lịch sử qua service và dùng `create_draft` cho draft. | Chốt hợp đồng đọc assessment hiện hành và kiểm lại đúng ID quyết định đã dùng khi tính Gap trước khi nối A2/draft. |

**Ranh giới module.** Reading sở hữu kết quả đọc, trích dẫn và đối chiếu quyết định Screening. Search sở hữu tiến độ, attempt, provenance và tập cặp đã thực thi. Gap Check sở hữu policy, assessment và khóa chống ghi lặp. Workflow sở hữu cạnh graph và truyền ID. Approval sở hữu snapshot và quyết định của reviewer. Code mới chỉ gọi public service/DTO của module khác. ORM và repository ở trong module sở hữu bảng. `domain.py` của Gap Check chứa phép tính thuần Python. `service.py` kiểm quyền, thu thập dữ liệu, gọi domain và quyết định phạm vi transaction. [Quy tắc triển khai module](module.md)

## 3. Hợp đồng bàn giao từ Reading

### 3.1. Chốt dữ liệu trong PostgreSQL

1. Thêm public read `read_gap_inputs()` trong `module_Reading/service.py`. Hàm nhận session/transaction đã mở, `caller_id`, `run_id`, `expected_plan_id`, `expected_plan_version`, `search_iteration`. Bổ sung đường đọc tương tự `get_reading_progress()` bằng cách tách phần đọc dùng chung. Wrapper của Reading vẫn tự mở transaction khi chạy riêng. Gap Check gọi phần đọc nhận session để tránh `db.begin()` lần hai.
2. Trong transaction do Gap Check sở hữu, khóa run với `runs.get_run(..., for_update=True)` và kiểm `RunStatus.SEARCHING`. Đọc plan A1 bằng `get_approved_plan()`, đối chiếu ID/version và dùng `read_search_progress()` của Search. Reading đọc tập quyết định hiện hành qua `Screening.get_reading_handoff()` và chỉ lấy kết quả có cùng `run_id`, plan/version, `candidate_id` và **ID quyết định `include` hiện hành**. Tái sử dụng phần đọc tập Screening và Reading của mốc trước. Truy vấn Search, Screening và Reading dùng cùng session khi chốt đầu vào.
3. Trả DTO thuần Python của Reading gồm số ứng viên chưa có quyết định, cặp ID còn chờ, danh sách `ReadingResultRef` hiện hành và các evidence tương ứng. Một evidence đầu vào của Gap cần kiểu công khai cho `evidence_id`, `reading_result_id`, `candidate_id`, `screening_decision_id`, `subquestion_ids` và `source_hash`. Reading kiểm thêm plan/version, `source_verified` và quan hệ evidence thuộc batch trước khi trả DTO. Graph truyền danh sách kết quả đã quan sát để phát hiện thay đổi ngay sau khi Reading trả state. ID từ graph chỉ dùng để so sánh với DB, không cấp quyền chọn evidence.
4. Evidence thủ công và bản ghi cũ có `reading_result_id=NULL` hoặc `subquestion_ids=NULL` vẫn đọc được qua API lịch sử. Coverage tự động chỉ dùng evidence từ batch workflow có liên kết câu hỏi con rõ ràng. Với dữ liệu cũ dùng plan có `subquestions` là chuỗi, tái sử dụng cách Reading gán `sq1`, `sq2` theo thứ tự. Đưa hàm chuyển đổi chung về hợp đồng công khai của Planning để hai module dùng đúng một cách gán, giữ nguyên JSON plan cũ và hash snapshot A1.

#### Điểm đối chiếu trong checkout

| Cần kiểm tra | Code hiện có |
| --- | --- |
| Graph nhận những ID nào từ Reading? | Node `reading()` ghi `reading_result_ids` và `evidence_ids` vào state. [Workflow node](../backend/app/workflow/nodes.py#L72) |
| Kết quả nào thuộc tập `include` hiện hành? | `get_reading_handoff()` lấy quyết định mới nhất cho từng ứng viên. `get_reading_progress()` đối chiếu ID ứng viên và ID quyết định để lấy kết quả đã lưu. [Screening service](../backend/app/module_screening/service.py#L277) · [Reading service](../backend/app/module_Reading/service.py#L217) |
| Gap Check sẽ chốt đầu vào ở đâu? | Hiện tại graph kết thúc sau Reading thành công. `read_gap_inputs()` và `assess_reading_results()` là các điểm vào dự kiến ở mốc này. Graph sẽ truyền `reading_result_ids` để đối chiếu với PostgreSQL. Gap Check lấy `evidence_ids` từ các batch hiện hành đã đọc lại. [Transition hiện tại](../backend/app/workflow/transitions.py#L31) · [Hợp đồng use case dự kiến](#51-hợp-đồng-use-case) |

#### Đọc trạng thái của từng kết quả

| Trường hợp | Dữ liệu Reading đã lưu | Cách Gap Check sử dụng |
| --- | --- | --- |
| Có evidence | `status=completed`, có `evidence_ids`. | Dùng `subquestion_ids` của evidence đã được đối chiếu với nguồn để tính coverage. |
| Thiếu toàn văn | `status=missing`, `missing_code=full_text_unavailable`, `evidence_ids=[]`. | Ghi nhận giới hạn về nguồn của ứng viên. |
| Đã đọc nhưng không tìm thấy evidence phù hợp | `status=missing`, `missing_code=no_matching_evidence`, `evidence_ids=[]`, có `source_hash`. | Ghi nhận đã đọc nguồn và chưa tìm thấy trích dẫn phù hợp. |

Cả hai kết quả `missing` đều có danh sách evidence rỗng. Đọc `missing_code` trên bản ghi tra theo `reading_result_id` để phân biệt nguyên nhân. Nếu Reading gặp lỗi kỹ thuật và ứng viên còn chờ, Gap Check sẽ trả `reading_incomplete` theo mục 3.2. [Logic lưu kết quả](../backend/app/module_Reading/service.py#L275)

**Bằng chứng hồi quy.** Ca tích hợp đổi quyết định từ `include` sang `exclude` sau khi đã lưu evidence. Khi gọi lại workflow, tập hiện hành chỉ còn kết quả của ứng viên khác, `evidence_ids=[]` và số lần tải toàn văn giữ nguyên. API lịch sử vẫn trả evidence của ứng viên đã bị loại. Ca này xác nhận hành vi ở bước Reading. Khi triển khai Gap Check, cần kiểm lại cùng tình huống tại `read_gap_inputs()`. [Ca kiểm thử PostgreSQL](../backend/tests/integration/test_runs_api.py#L314)

### 3.2. Điều kiện tạo assessment

| Tình huống | Kết quả tại lớp service |
| --- | --- |
| Search vòng hiện tại `completed`, Screening xong, mọi `include` hiện hành có `completed` hoặc `missing` | Tính policy từ tập hiện hành. |
| Search vòng hiện tại `partial`, hết attempt đang chạy và các bước sau Search đã xong | Có thể tính coverage. Ghi rõ cặp nguồn/query bị lỗi trong metadata, reason và giới hạn bàn giao. Với đủ coverage, policy demo cho phép đưa sang reviewer A2; với coverage thiếu, có thể đề xuất Search bổ sung hoặc draft kèm lỗi nguồn. |
| Search có attempt đang chạy, `incomplete` hoặc `failed` | Ưu tiên `search_busy` khi có attempt đang chạy, kể cả khi cặp khác đã hết retry. Nếu không còn attempt đang chạy, dùng `search_incomplete` cho tập còn pending và `search_failed` khi vòng đã kết thúc với toàn bộ cặp thất bại. Workflow giải quyết ở node Search trước. |
| Screening còn chưa quyết định, Reading còn pending/lỗi kỹ thuật, hoặc quyết định mới khiến một `include` mất kết quả tương ứng | Trả `blocked` với mã như `screening_incomplete` hoặc `reading_incomplete`. Mốc tiếp theo dựng lại từ DB, chạy lại bước còn thiếu. |
| Tập `include` rỗng và Screening đã xong | Tập đầu vào hợp lệ. Coverage bằng `0` và toàn bộ câu hỏi nằm trong danh sách thiếu. Ghi rõ `no_included_candidates`. |
| Plan/A1 không còn hiện hành, run đổi trạng thái hoặc ID do workflow truyền đã cũ | Trả `GapCheckConflict` hoặc `ApprovalConflict`. Giữ lịch sử và yêu cầu runner đọc lại trạng thái hiện hành. |
| Plan hiện hành không có câu hỏi con hợp lệ hoặc có ID trùng | Trả lỗi hợp đồng plan và không commit assessment. Dữ liệu plan revision đi qua Planning/A1. |

## 4. Chính sách Gap Check ở lớp domain

### 4.1. Tính coverage và giải thích kết quả

Đề xuất policy demo `coverage_v1`. Duy trì một fixture có đáp án trước khi dùng với dữ liệu thật. Mẫu số là toàn bộ ID câu hỏi con của plan A1. Tử số là số ID duy nhất có ít nhất một trích dẫn hợp lệ đã được Reading liên kết. `missing_evidence` hiện là danh sách chuỗi cho API và Report. Tạo giá trị ổn định theo thứ tự câu hỏi của plan, ví dụ `sq2 · Chưa có trích dẫn đã xác minh được liên kết`. Đưa `covered_subquestion_ids`, `missing_subquestion_ids`, lý do thiếu theo candidate và giới hạn nguồn vào metadata để đọc lại được phép tính.

```python
question_ids = tuple(question.id for question in questions)
covered = {
    question_id
    for evidence in eligible_evidence
    for question_id in evidence.subquestion_ids
}
missing = tuple(question_id for question_id in question_ids if question_id not in covered)
coverage = (len(question_ids) - len(missing)) / len(question_ids)
```

Kiểm tra plan có ít nhất một câu hỏi và ID duy nhất trước phép chia. Quy tắc ingest loại các liên kết ngoài plan. Nếu một batch workflow đã lưu chứa liên kết ngoài plan hoặc sai quan hệ FK, service trả lỗi toàn vẹn dữ liệu kèm ID để điều tra. Dùng mỗi `evidence_id` một lần và sắp xếp ổn định theo UUID trước khi ghi assessment. Khi một evidence hợp lệ liên kết `sq1` và `sq2`, cả hai câu hỏi được tính đã có trích dẫn. `source_verified` xác nhận trích dẫn khớp nguồn. Mức độ hỗ trợ kết luận, chất lượng nghiên cứu và đối chiếu mâu thuẫn cần reviewer đánh giá. Mốc tự động này đặt `contradictions=[]` và ghi rõ `contradiction_review="not_evaluated"` trong metadata và reason để người đọc hiểu phạm vi đánh giá.

### 4.2. Ngân sách và thứ tự chọn nhánh

Đề xuất đơn vị `budget_used` cho assessment do workflow tạo là **số vòng Search đã có attempt của plan này**, kể cả vòng gặp lỗi. Thêm public `count_attempted_rounds()` trong `module_search/service.py`, nhận transaction đã có, scope run/caller/plan và ủy quyền `COUNT(DISTINCT iteration)` cho repository Search. Đọc lỗi và tiến độ theo đúng các cặp thuộc vòng đã duyệt. `SearchProgress.exhausted` hiện chỉ trả các cặp, nên nếu cần mã lỗi để giải thích hoặc chọn cặp bổ sung, Search công bố mã lỗi cuối từ các attempt của tập đó qua DTO đọc, còn Gap Check không truy cập bảng `search_attempts`. Giữ giới hạn retry theo cặp của Search tách khỏi số vòng này. Đề xuất cấu hình `gap_max_search_rounds` có mặc định `1` cho gói đầu, nghĩa là dùng vòng Search ban đầu rồi ra quyết định. Dùng cấu hình lớn hơn khi đã lắp và thử được Search có mục tiêu. Giá trị do caller gửi trong `AssessmentCreate` của luồng thủ công tiếp tục theo hợp đồng hiện hành, không dùng để cấp ngân sách cho workflow.

| Ưu tiên | Điều kiện | `next_action` / kết quả |
| --- | --- | --- |
| 1 | Cổng dữ liệu ở mục 3 chưa đạt | Dừng với mã lỗi tương ứng. |
| 2 | Có yêu cầu sửa scope/plan đã được ghi và use case revision sẵn sàng | `return_to_a1`, kèm lý do và ID yêu cầu. Bật ở gói vòng phản hồi. Coverage thấp tự nó không chứng minh scope cần sửa. |
| 3 | Coverage `1.0` và có evidence hợp lệ | `proceed`. Đây là đề nghị trình A2, reviewer vẫn quyết định. Kiểm `missing_subquestion_ids` rỗng để tránh so sánh ngưỡng số thực trong nhánh. |
| 4 | Còn thiếu câu hỏi, còn ngân sách, có ít nhất một cặp nguồn/query được A1 duyệt và gắn đúng câu hỏi thiếu, cơ chế vòng bổ sung đã bật | `return_to_search`, lưu tập cặp đã chọn và `next_search_iteration`. |
| 5 | Còn thiếu câu hỏi và đã hết ngân sách hoặc chưa có cơ chế/tập query phù hợp để chạy tiếp | `create_draft`, phân biệt `search_budget_exhausted`, `targeted_search_not_enabled` hoặc `no_approved_query_for_gap` trong metadata. Giữ thông tin nguồn thiếu và lỗi một phần trong reason. |

`return_to_a1` cần yêu cầu scope có căn cứ và dữ liệu bền vững do Planning/Runs/Approval cung cấp qua public contract. Chốt quyền tạo yêu cầu và payload trước khi bật. Yêu cầu chờ được ghi khi run còn `SEARCHING` để Gap có thể kiểm và ghi assessment. Tại node xử lý `return_to_a1`, Planning/Runs tiêu thụ yêu cầu dưới khóa run, tạo plan version mới cùng chuyển trạng thái/audit, rồi Approval tạo A1 cho version đó. Dùng ID yêu cầu làm khóa khi resume để tránh sinh thêm plan version. Kết quả lịch sử tiếp tục gắn với plan cũ. Lúc chưa có revision, sử dụng các nhánh đã lắp của gói đầu, còn hành động thủ công đã ghi vẫn đọc được trong lịch sử.

## 5. Triển khai service, schema và khả năng chạy lại

### 5.1. Hợp đồng use case

Thêm `assess_reading_results()` trong `module_Gap_Check/service.py`. Hàm nhận `db`, `caller_id`, `run_id`, `expected_plan_id`, `expected_plan_version`, `search_iteration` và policy do `ServiceSteps` lắp từ config. Nhận thêm `expected_reading_result_ids: tuple[UUID, ...] | None`. `None` dùng cho gọi trực tiếp khi yêu cầu tính từ tập hiện hành. Workflow luôn truyền tuple ID mà Reading đã trả. Tuple rỗng có nghĩa là quan sát tập rỗng, nên vẫn đối chiếu theo tập ID với dữ liệu đã lưu. Trả `GapAssessmentRef` sau commit với `assessment_id`, `assessment_iteration`, `search_iteration`, `next_action` và `evidence_ids`. Kèm `next_search_iteration`/ID yêu cầu revision nếu hành động cần ở gói sau.

1. Mở `db.begin()`, khóa run, xác thực owner và plan A1 snapshot. Đọc Search, Screening và Reading qua các hợp đồng nhận transaction bên gọi. So sánh plan/version và tập ID quan sát nếu có.
2. Chuẩn hóa snapshot đầu vào và tính fingerprint. Đọc hàng Gap hiện hành của plan cùng bất kỳ assessment workflow trùng khóa. Nếu hàng trùng vẫn là assessment hiện hành, trả cùng ID sau transaction. Nếu hàng trùng đã bị một assessment mới hơn thay thế, trả `gap_assessment_superseded` để workflow hiển thị xung đột cho người vận hành. Nếu đầu vào thật sự đổi và có fingerprint mới, ghi thêm một assessment có `iteration` mới, giữ lại toàn bộ assessment trước đó. Hành vi này cũng áp dụng khi assessment liền trước được ghi thủ công.
3. Gọi policy thuần Python và map sang `GapAssessment`. Dùng helper ghi trong `repository.insert_assessment()` để cấp số thứ tự, kiểm unique và flush. Chuyển sang DTO trước khi đóng session, chỉ trả tới graph sau commit. Toàn bộ bước này là đọc/ghi DB và tính toán nội bộ, có thể dùng `run_in_threadpool` cân bằng với các bước DB đồng bộ hiện có.
4. Nếu Search/Screening/Reading ghi thay đổi sau commit, assessment cũ vẫn là lịch sử. Khi workflow resume hoặc khi một bước sau đọc nó để tạo output, đối chiếu snapshot hiện hành. Ví dụ `include v1 → include v2` làm mất hiệu lực của batch v1 kể cả khi ứng viên vẫn được include. Nếu v2 đã đọc xong, snapshot mới sinh assessment mới.

### 5.2. Migration bổ sung vào `gap_assessments`

Giữ bảng hiện có và bổ sung một revision sau migration Reading. Chạy `alembic heads` để lấy revision thực tế trước khi tạo. Để các hàng cũ hợp lệ, bổ sung cột nullable và coi hàng có `input_fingerprint=NULL` là assessment thủ công hoặc lịch sử. Luồng workflow luôn điền đủ metadata. Hợp đồng `AssessmentResponse` hiện hữu tiếp tục giữ nguyên danh sách trường.

| Trường | Kiểu và mục đích |
| --- | --- |
| `search_iteration` | Integer dương cho assessment workflow, xác định vòng Search đã đánh giá. `gap_assessments.iteration` vẫn là số thứ tự assessment theo plan. Một vòng Search có thể có nhiều assessment nếu dữ liệu Reading thay đổi. |
| `input_fingerprint` | SHA-256 dạng hex. Unique `(plan_id, search_iteration, input_fingerprint)` cho hàng workflow. Dùng unique index có điều kiện `input_fingerprint IS NOT NULL` để giữ tương thích hàng cũ. |
| `workflow_context` | JSONB chứa `policy_version`, cấu hình policy thực dùng, `reading_result_ids`, quyết định Screening theo candidate, hash nguồn/evidence và liên kết câu hỏi đã chọn, số vòng Search, các cặp lỗi, lý do thiếu theo candidate, danh sách câu hỏi được phủ/thiếu và `reason_code`. Khi bật vòng phản hồi, có thêm query đã cấp phát cùng số vòng đích hoặc ID yêu cầu revision. |

Thêm ràng buộc các trường metadata cùng có hoặc cùng null cho hàng cũ. Kiểm tra `search_iteration > 0` với hàng workflow. Tính hash từ các đầu vào đã chuẩn hóa gồm plan ID/version, `run.state_version` tại lúc đánh giá, vòng Search, policy version và cấu hình hiệu lực, facts Search có ảnh hưởng đến policy, ID quyết định `include` hiện hành, ID kết quả Reading cùng trạng thái, lý do thiếu, evidence ID/hash và danh sách câu hỏi. Lưu `run_state_version` trong context để đọc lại. Gói đầu giữ run ở `SEARCHING` khi Gap quyết định, nên resume cùng trạng thái có thể dùng lại hash. Nếu run đổi version thực sự, khóa cũ hết hiệu lực. Chốt quy tắc chuyển trạng thái và kiểm thử snapshot trước khi bước downstream mới tăng version của run đang chờ duyệt. Khi mở nhánh revision hay Search bổ sung, thêm ID yêu cầu scope hoặc tập cặp được duyệt/đã cấp phát vào đầu vào tương ứng. Serialize JSON với key ổn định, UUID dạng chuỗi và sắp xếp các danh sách dạng tập trước khi hash. Loại timestamp của lần đọc, request ID và thứ tự trả hàng ngẫu nhiên khỏi khóa.

Các service ghi assessment, Search, Screening và Reading đều sử dụng khóa run theo hợp đồng đang hoặc sẽ lắp ở mốc trước. Giữ một transaction ngắn để tránh dữ liệu thay đổi giữa tính toán và ghi. Unique index bảo vệ khóa replay tại DB. Ca lỗi DB phải rollback cả assessment và `workflow_context`. Với hai invocation cùng đầu vào, chỉ một bên ghi, bên sau đọc lại cùng ID sau khi có khóa. Với lỗi sau commit trước khi graph trả kết quả, runner dựng lại cùng snapshot và tìm được assessment đã ghi.

### 5.3. API thủ công và an toàn với các bước tiêu thụ

`POST /api/v1/runs/{run_id}/gap-check/assessments` tiếp tục dùng `AssessmentCreate` và lịch sử `iteration`. `GET` giữ thứ tự theo plan version và số thứ tự assessment, gồm cả hàng do workflow tạo qua cùng DTO công khai. Đặt `read_latest_assessment()` trong `module_Gap_Check/queries.py`, trả DTO đánh giá và metadata mà bước sau cần. Query chỉ phụ thuộc code của Gap Check và session được cấp, để Approval đọc qua hợp đồng công khai mà không nhập ngược service Gap đang gọi A1. Kiểm quyền ở service gọi reader trong transaction đã xác thực owner và plan. Dùng public helper tự kiểm quyền cho các trường hợp gọi từ workflow. Repository Gap chỉ được import trong module sở hữu.

API A2/Report hiện có thể đọc assessment mới nhất ngay cả khi graph dừng sau Gap. Gói đầu có thể nghiệm thu tới `assessment_id` trên DB kiểm thử. Trước khi bật auto assessment cho người dùng qua runtime, thêm guard ở cả điểm vào HTTP hiện hữu lẫn đường gọi tự động A2/draft. A2 hiện chỉ đối chiếu candidate vẫn có `include`. Với assessment workflow, bước tiêu thụ phải kiểm đúng `assessment_id` hiện hành và **chính ID quyết định Screening** được lưu trong context, đối chiếu batch/evidence hiện hành và điều kiện Search/Reading. Dùng public contract đọc của Gap Check và Reading. Nếu workflow đang giữ ID cũ và thao tác thủ công vừa ghi assessment mới hơn, chặn đường tự động bằng `gap_assessment_superseded`. Luồng API thủ công tiếp tục áp dụng quy tắc hiện có đối với assessment thủ công hiện hành. Gói nối kế tiếp cần có ca kiểm stale assessment ở cả hai điểm vào. [A2 hiện hành](../backend/app/module_Approval/evidence.py), [Report hiện hành](../backend/app/module_report/service.py)

## 6. Nối LangGraph và thiết kế vòng phản hồi

### 6.1. Nối node cho gói đầu

1. Trong `workflow/nodes.py`, thêm `Steps.assess_gaps(run_id, plan, iteration, *, actor_id, reading_result_ids)` và node `gap_check`. `ServiceSteps.assess_gaps()` mở session trong threadpool, gọi public use case rồi map kết quả cho graph. State bổ sung `gap_status`, `gap_assessment_id`, `gap_assessment_iteration`, `gap_next_action` và `gap_error_code` khi lỗi. `WorkflowState.iteration` tiếp tục biểu thị vòng Search.
2. Trong `transitions.py` và `graph.py`, nối `reading.completed` và `reading.empty` sang `gap_check`. `reading.blocked` và `reading.failed` đi theo `stop`. Sau Gap Check thành công, kết thúc lượt chạy và trả hành động. Khi service phát hiện kết quả stale hoặc cổng chưa đạt, `stop_reason` dùng mã cụ thể như `gap_reading_incomplete` hoặc `gap_assessment_superseded`.
3. Giữ đoạn `START → reading` khi resume. Reading đọc lại kết quả hiện hành và bỏ qua I/O cho những bài đã xử lý. Gap Check dựng lại fingerprint từ DB rồi trả assessment đã commit. Sau khi lắp stage tiếp theo, chỉ thêm đường vào từ Gap/A2 khi có đủ quy tắc kiểm tra hiệu lực snapshot và trạng thái đã ghi.

```python
async def gap_check(state: WorkflowState) -> dict:
    result = await steps.assess_gaps(
        state["run_id"],
        PlanRef(state["plan_id"], state["plan_version"]),
        state["iteration"],
        actor_id=actor_id,
        reading_result_ids=tuple(state["reading_result_ids"]),
    )
    return {
        "stage": RunStage.GAP_CHECK,
        "gap_status": result.status,
        "gap_assessment_id": result.assessment_id,
        "gap_assessment_iteration": result.assessment_iteration,
        "gap_next_action": result.next_action,
        "gap_error_code": result.error_code,
    }
```

`result` ở ví dụ là DTO của `Steps`, bọc success hoặc các lỗi nghiệp vụ có thể dự kiến. Với `blocked`/`failed`, các trường assessment tùy chọn là `None`. Giữ exception ngoài dự kiến ở lớp log lỗi vận hành. Node truyền quyết định, policy vẫn ở Gap Check.

### 6.2. Chỉ mở `return_to_search` khi qua đủ điều kiện

1. **Chốt mục tiêu trong plan A1.** `PlanQuery` hiện có `id`, `source`, `text`. Khi triển khai vòng bổ sung, thêm liên kết query → subquestion ID vào version plan đã duyệt theo contract Planning. Với plan cũ, giữ JSON snapshot và chạy Search ban đầu bình thường. Để chọn cặp bổ sung, kiểm liên kết nằm trong `missing_subquestion_ids`, nguồn/query thuộc A1 và có lý do chạy lại, ví dụ cặp liên quan đã thất bại trong vòng trước và lỗi được phân loại có thể thử lại. Loại cặp đã thành công ở vòng trước nếu không có tiêu chí mới đã được duyệt. Hợp đồng hiện có nhận `only` và chỉ lọc trong tập cặp A1, phù hợp để giới hạn tập gửi provider.
2. **Cấp vòng cùng lúc ghi assessment.** Với `return_to_search`, lưu `next_search_iteration` và tập cặp chuẩn hóa ngay trong `workflow_context`. Có thể dùng unique index theo `(plan_id, next_search_iteration)` trên khóa vòng đích được trích xuất từ metadata, hoặc cột integer nullable riêng nếu cần truy vấn thường xuyên. Bảo vệ cấp phát trong transaction khóa run, đối chiếu yêu cầu đã cấp trước khi tạo mới. Đếm vòng đã mở từ dữ liệu attempt và coi yêu cầu đang chờ như một slot đã đặt. Resume dùng lại yêu cầu cùng vòng, kể cả khi crash trước attempt đầu tiên. Nếu chưa chạy và input đã stale do scope/Screening đổi, báo xung đột để đối soát yêu cầu. Khi đã có attempt, giữ provenance của vòng đó và tiếp tục trên cùng vòng hoặc kết thúc bằng lỗi rõ ràng.
3. **Đồng bộ progress với tập query được cấp.** Cho `read_search_progress()`/`get_search_progress()` nhận tập cặp kỳ vọng đã kiểm, và dùng đúng tập này khi tính pending/completed/partial. Cho `ServiceSteps.search()` chạy tập đó với `execute_search(..., only=..., expected_plan_id=...)`. Áp dụng cùng vòng/tập cặp khi Reading và Gap kiểm cổng Search. Nếu chỉ filter ở execute và progress vẫn đợi toàn bộ query của plan, vòng bổ sung sẽ treo ở `incomplete`. Giữ logic lỗi vĩnh viễn, retry hữu hạn, `busy` và attempt đã lưu của Search.
4. **Dựng thứ tự chạy từ DB.** Khi bật vòng phản hồi, thay `iteration=1` cố định trong `load_state()` bằng logic đọc yêu cầu Search từ assessment của plan hiện hành và đối chiếu attempts qua public Search service. Nếu vòng đã cấp còn pending, vào Search của vòng đó. Nếu vòng Search đã xong, Screening và Reading đọc tập ứng viên tích lũy theo plan mà Search hiện đang lưu. Reading dùng lại kết quả của candidate cũ còn cùng quyết định và xử lý phần mới. Gap dùng evidence hiện hành từ mọi vòng trong cùng plan. Cổng Search kiểm trạng thái của vòng hiện tại, còn metadata ghi riêng giới hạn của vòng hiện tại và các lỗi chưa được khắc phục từ vòng trước. Vòng mới phải có lý do và phạm vi cụ thể. Không tạo thêm vòng chỉ vì lần trước trả kết quả rỗng hoặc do đọc lại cùng assessment.

`return_to_a1` triển khai theo một cạnh riêng sau khi có use case tạo plan revision đầy đủ. Test chứng minh vòng Search của version cũ không thể dùng cho version mới và Search chỉ bắt đầu sau A1 mới. [Planning service](../backend/app/module_planning/service.py), [Approval service](../backend/app/module_Approval/service.py)

## 7. Kiểm thử theo quy tắc một module

| Lớp | Ca kiểm thử cần có |
| --- | --- |
| Unit policy | `sq1` có nhiều evidence vẫn tính một lần, một evidence có thể liên kết nhiều `sq`, có hoặc không có evidence, coverage đủ/thiếu, plan sai schema, phân biệt `missing` với lỗi kỹ thuật, Search hoàn tất một phần, hết/đủ budget, lý do và thứ tự chọn hành động ổn định. |
| Public contract Reading → Gap | `include v1 → exclude`, `include v1 → include v2`, evidence từ plan khác/owner khác, evidence cũ thiếu metadata, batch thiếu hoặc bị hỏng bị chặn. Đọc dữ liệu theo ID và phân biệt `no_matching_evidence` với `full_text_unavailable`. |
| PostgreSQL/migration | Nâng từ revision Reading; hàng Gap cũ vẫn đọc được. Kiểm cột, `CHECK`, unique, rollback và readback từ session mới. Chạy hai connection có seed đã commit để kiểm chống ghi trùng. Dùng hai snapshot cùng vòng Search nhưng khác quyết định hợp lệ để kiểm `iteration` assessment tăng, `search_iteration` giữ nguyên. |
| Public service Gap | Có coverage đúng, evidence ID/plan đúng, lý do và ngân sách đọc lại từ DB. Gọi lại với cùng ngữ cảnh lấy đúng ID. Sau commit rồi dựng graph mới cũng lấy lại ID cũ. Assessment mới hơn do API tạo khiến replay tự động cũ báo superseded. |
| API đang sử dụng | `POST` vẫn `201`, `GET` trả cả lịch sử cùng thứ tự. Kiểm kiểu JSON thô, đúng UUID dạng chuỗi, coverage dạng số, budget/iteration dạng số nguyên, các mảng và timestamp. `422` với coverage ngoài khoảng, budget sai hoặc action lạ. `409` với evidence ngoài plan hay A1 chưa duyệt. `404` với caller khác. |
| Graph | Reading `completed`/`empty` gọi đúng một node Gap. Reading đang lỗi không gọi Gap. `proceed` và `create_draft` trả đúng ID/nhánh. Tập ID thay đổi giữa node Reading và Gap sinh lỗi dự kiến. Resume chưa gọi lại full-text/LLM khi dữ liệu Reading cũ còn hiệu lực. |
| Vòng phản hồi ở gói sau | `return_to_search` chạy đúng subset A1, resume dùng cùng vòng sau khi crash, hết budget tạo draft có lý do. Vòng bổ sung thành công rỗng không mở vòng mới vô hạn. `return_to_a1` phát đúng yêu cầu sửa plan và Search chưa gọi cho version mới khi chưa có A1 mới. |
| Cổng tiêu thụ ở chặng sau | A2/draft từ chối assessment stale khi quyết định thay đổi, kể cả `include → include`, và kiểm đúng batch/evidence đã dùng để tính coverage. `proceed` chỉ đề nghị reviewer duyệt. |

### Kịch bản tích hợp qua điểm vào thật

1. Dùng PostgreSQL kiểm thử đã chạy migration và fixture Search/Reading cố định. Mở rộng test Reading → Gap dựa trên kịch bản B6. Tạo run, tạo plan có `sq1`/`sq2`, dừng A1, duyệt snapshot rồi tiếp tục qua Search, Screening và Reading.
2. Với kịch bản đủ coverage, cung cấp hai evidence hợp lệ hoặc một evidence liên kết cả hai câu hỏi. Xác nhận Gap trả `proceed`, kiểm `assessment_id` bằng `GET /api/v1/runs/{run_id}/gap-check/assessments`, rồi đọc hàng DB và metadata bằng session khác.
3. Với kịch bản thiếu coverage, dùng ví dụ mục 1. Qua `GET /api/v1/runs/{run_id}/gap-check/assessments`, xác nhận `coverage=0.5`, `budget_used=1`, `next_action="create_draft"`, cùng `missing_evidence` và `reason` thể hiện giới hạn tìm bổ sung. Qua DTO đọc nội bộ hoặc DB, kiểm `workflow_context.missing_subquestion_ids=["sq2"]`. Lấy `evidence_ids` đọc lại qua `GET /api/v1/runs/{run_id}/evidence`, đối chiếu plan, candidate, hash và locator với batch Reading.
4. Dựng `ServiceSteps`/graph mới và gọi cùng run. Kiểm assessment ID, số hàng, kết quả Reading và số lần gọi provider/LLM giữ nguyên. Ở test riêng, cập nhật quyết định trong lúc runner đi từ Reading sang Gap bằng kết nối khác, rồi kiểm việc chặn snapshot cũ hoặc tính lại sau khi Reading chạy cho quyết định mới.
5. Sau bộ test có fixture, chạy thử một run với nguồn và LLM cấu hình thật khi sẵn có. Lưu `run_id`, plan/version, Search iteration, các ID Reading/evidence và `assessment_id`; báo coverage, lý do, lỗi nguồn và giới hạn quan sát được. Gắn nhãn rõ test fixture và kết quả chạy nguồn thật.

Các lệnh dự kiến sau khi triển khai. Trỏ `DATABASE_URL` vào PostgreSQL kiểm thử trước khi chạy Alembic.

```powershell
Set-Location backend
uv run alembic heads
uv run alembic upgrade head
uv run alembic current
uv run pytest tests/test_gap_check_policy.py -q
uv run pytest tests/integration/test_runs_api.py -k 'gap_check or reading or workflow' -q
uv run pytest -q
```

`tests/test_gap_check_policy.py` là file đề xuất. Fixture `RunsApiTest` hiện dùng transaction bọc ngoài và savepoint. Ca kiểm hai kết nối/commit thực dùng PostgreSQL kiểm thử với seed đã commit để cả hai phiên nhìn thấy cùng dữ liệu.

## 8. Trình tự bàn giao

| Gói | File chính | Điều kiện sang bước sau |
| --- | --- | --- |
| 1. Hợp đồng bàn giao | `module_Reading/service.py`, `domain.py`, public service Planning/Search nếu cần phần đọc dùng chung | PostgreSQL trả đúng batch/evidence theo ID quyết định mới nhất và có ca dữ liệu bị từ chối. |
| 2. Gap Check ra quyết định | `module_Gap_Check/domain.py`, `service.py`, `models.py`, `repository.py`, migration, test policy | Policy deterministic, ràng buộc DB, rollback, replay và API cũ qua kiểm thử. |
| 3. Nối graph | `workflow/steps.py`, `state.py`, `nodes.py`, `transitions.py`, `graph.py`, test tích hợp | Hai đường `proceed`/`create_draft` đi từ Reading đến assessment đã commit, resume giữ nguyên ID. Gap output ghi rõ mức đánh giá và lỗi nguồn nếu có. |
| 4. Mở vòng phản hồi | Planning/A1, Search, Gap Check và logic resume | Cả hai hành động quay lại có hợp đồng và test. Giới hạn vòng tính từ dữ liệu DB, Search khớp subset và plan revision trở lại A1. |

- [x] Gap Check có DTO/use case công khai, policy thuần Python, kiểm quyền và các ca hợp lệ/bị từ chối.
- [x] Migration `6c392e18bc34` chạy trên PostgreSQL kiểm thử. Có readback theo `assessment_id`, chống ghi trùng qua hai kết nối và rollback khi vi phạm ràng buộc.
- [x] Graph nối Reading `completed`/`empty` đến Gap Check. Tiến độ Search và số thứ tự assessment dùng hai trường riêng.
- [x] API giữ hợp đồng HTTP/JSON. Lịch sử evidence và assessment cũ vẫn truy được.
- [x] Hai điểm vào HTTP hiện hữu cho A2 và draft kiểm lại snapshot của assessment workflow. Test thay quyết định `include` bằng một quyết định `include` mới và xác nhận hai đường trả `409`.
- [ ] Nối graph tự động từ Gap Check sang bước tiêu thụ, mở vòng Search theo câu hỏi thiếu và nối revision về A1 theo thiết kế các gói sau.

### Lượt thử với Europe PMC và Groq

Ngày 2026-12-14, run `49caef23-900e-429e-9e11-0b6961e9aaac` dùng plan `f90d8edb-7f4e-4a50-ac47-4989ce5e7b95` version 1 trong DB kiểm thử `deep_research_gapcheck_test`. Vòng Search 1 lưu 14 ứng viên từ một query thành công. Query còn lại hết retry với `timeout`, nên trạng thái Search là `partial`. Lượt đầu dừng ở giới hạn 10 ứng viên. Sau khi nâng giới hạn của lượt thử lên 20 và resume, Screening hoàn tất cả 14 ứng viên.

Reading dừng với `provider_timeout` tại candidate `4a4c793a-28a8-4876-9219-5eaa7fc4735a`, kể cả khi resume lại. Run này chưa có Reading result, evidence hay assessment để báo coverage. Các nhánh `proceed` và `create_draft` đã đi hết graph với dữ liệu fixture trên PostgreSQL.

Sau khi tăng timeout tải toàn văn từ 10 lên 60 giây, resume cùng run đã tra được PMCID cho PMID `36005642` trong 21,41 giây và tải `PMC9414726/fullTextXML` trong 11,75 giây. Cả hai request trả HTTP 200. Lượt thử tiếp theo xác nhận Groq trả HTTP 413 với mã `rate_limit_exceeded` và loại `tokens`. Reading dừng ở bước gọi LLM, vẫn chưa ghi Reading result hay assessment. Bộ test sau thay đổi có 114 test và 27 subtest pass.

Reading hiện chia bài theo mục và đoạn nguyên vẹn. Mỗi lô mang tiêu đề bài, đường dẫn mục và câu hỏi con. Khi một mục cần tách, đoạn ranh giới được lặp lại nếu vừa ngân sách. ID đoạn và locator gốc được giữ để kiểm chứng trích dẫn và gộp phần trùng. Nếu các trích dẫn cho cùng câu hỏi đến từ nhiều mục, Reading gửi lại các đoạn gốc liên quan để đối chiếu. Ngân sách đầu vào dùng kích thước UTF-8 làm ước lượng trước khi gọi LLM. Nếu cả đoạn hoặc ngữ cảnh đối chiếu tối thiểu không vừa ngân sách, Reading trả lỗi kỹ thuật và giữ bài để xử lý lại.

Groq trả `413` thì Reading chia lô bị từ chối nếu lô còn nhiều đoạn. Với `429` có `Retry-After`, Reading chờ và thử lại tối đa ba lần trong tổng ngân sách chờ 60 giây cho mỗi lô. Reading vẫn commit theo từng bài sau khi các lô và phần đối chiếu hoàn tất. Bộ test sau thay đổi có 119 test và 27 subtest pass.

Resume run PROVIT sau khi chia lô đã lưu đủ 6 kết quả Reading, gồm 4 bài có tổng cộng 4 trích dẫn đã xác minh và 2 bài có trạng thái `no_matching_evidence`. Gap Check commit assessment `2d8ad0da-4460-4edc-96f5-a9070d8935fb`, coverage `1.0`, hành động `proceed`. Search vẫn là `partial` với một cặp lỗi `timeout`. Lượt resume tiếp theo trả lại đúng assessment ID.
