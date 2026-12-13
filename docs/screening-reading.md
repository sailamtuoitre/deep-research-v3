# Kế hoạch nối Screening với Reading

**Mốc đầu vào:** `21f260f` (`B6: Verify persisted workflow through Screening`). Đối chiếu với checkout hiện tại, gồm các thay đổi Planning và Reading đã stage. Các bước dưới đây là thiết kế đề xuất để triển khai tiếp sau B6.

## 1. Mục tiêu và điểm hoàn thành

Khi Screening đã có quyết định cho toàn bộ ứng viên thuộc plan đang được A1 duyệt, workflow tự gọi Reading cho các ứng viên có **quyết định mới nhất** là `include`. Reading lấy toàn văn qua provider hiện có, kiểm tra mọi trích dẫn với nguồn và lưu kết quả vào PostgreSQL. Khi gọi lại cùng `run_id`, workflow đọc lại kết quả đã commit và chỉ xử lý ứng viên còn thiếu kết quả cho quyết định hiện hành.

Một lượt Reading kết thúc khi mỗi ứng viên `include` hiện hành có một kết quả đã lưu, gồm `completed` kèm evidence hoặc `missing` kèm lý do. Lỗi kỹ thuật để ứng viên ở trạng thái còn việc và trả lỗi có mã để lần gọi sau tiếp tục. Khi bước này hoàn tất, graph kết thúc lượt gọi và trả danh sách ID đã lưu để làm đầu vào cho thiết kế [Reading → Gap Check](reading-gapcheck.md). Chính sách coverage, tìm bổ sung và A2 thuộc các bước sau.

Ví dụ, plan hiện hành có ba ứng viên. A có quyết định `include` và toàn văn JATS chứa đoạn phù hợp. B có quyết định `include`, nhưng nguồn hiện không cung cấp toàn văn đọc được. C có quyết định `uncertain` vì thiếu abstract. Kết quả là A có ID evidence, B có lý do `full_text_unavailable`, C giữ nguyên kết quả Screening. Lần gọi lại đọc A và B từ DB, với số lần gọi provider và agent không tăng nếu các quyết định và ngữ cảnh vẫn còn hiệu lực.

## 2. Đọc codebase theo luồng thực thi

| Điểm đọc | Hành vi đã có | Việc cần bổ sung |
| --- | --- | --- |
| [workflow/steps.py](../backend/app/workflow/steps.py) | `ServiceSteps.load_state()` đọc run, plan, A1, Search và `count_undecided()`. `derive_entry()` trả `reading` khi số ứng viên chưa có quyết định bằng 0. `screen_all()` xử lý ngân sách và provenance của Screening. | Inject dependency của Reading, gọi use case Reading và dựng kết quả cho node. |
| [workflow/nodes.py](../backend/app/workflow/nodes.py), [transitions.py](../backend/app/workflow/transitions.py), [graph.py](../backend/app/workflow/graph.py) | `after_screening()` trả `reading` khi `screening_status == "completed"`. `ENTRY_NODES["reading"]` đang trỏ tới `END`. | Đăng ký node `reading`, nối cả nhánh sau Screening và nhánh vào thẳng khi resume. |
| [module_screening/service.py](../backend/app/module_screening/service.py), [repository.py](../backend/app/module_screening/repository.py) | Có `count_undecided()` và `get_latest_decision()`. Repository lấy quyết định mới nhất theo `version`. | Công bố hợp đồng đọc tập ứng viên đủ điều kiện của một plan. |
| [module_Reading/service.py](../backend/app/module_Reading/service.py), [agent.py](../backend/app/module_Reading/agent.py) | `_target()` khóa run, kiểm tra quyền, plan đã duyệt, trạng thái `SEARCHING` và `include`. `record_agent_evidence()` tải và parse JATS/PDF, dựng `PassageIndex`, gọi agent, kiểm `subquestion_ids` và đối chiếu excerpt trước khi ghi. | Tái sử dụng các bước này cho Reading trong workflow. Thêm hợp đồng đọc tiến độ và ghi kết quả có thể resume. |
| [module_Reading/models.py](../backend/app/module_Reading/models.py), [repository.py](../backend/app/module_Reading/repository.py) | `EvidenceRecord` lưu plan/version, candidate, paper, locator và thông tin nguồn. `list_evidence()` trả lịch sử theo `run_id`. | Lưu kết quả Reading theo quyết định Screening. Lưu liên kết câu hỏi con mà agent đã trả và service đã kiểm tra. |
| [module_Reading/router.py](../backend/app/module_Reading/router.py), [main.py](../backend/app/main.py) | API đọc toàn văn và ghi evidence thủ công. Endpoint agent trong phần stage lấy LLM chung từ lifespan và trả `201` khi có evidence, `200` khi proposal hợp lệ cho biết không tìm thấy evidence. | Dùng cùng logic kiểm tra nguồn. Lắp dependency Reading tại điểm tạo `ServiceSteps` của workflow. |
| [Test tích hợp](../backend/tests/integration/test_runs_api.py), [test workflow](../backend/tests/test_workflow_search.py), [test Reading agent](../backend/tests/test_reading_agent.py) | Có kịch bản B6, test các nhánh graph, unit test agent và các ca ghi/đọc evidence JATS/PDF ở API. | Mở rộng kịch bản B6 tới evidence đã lưu. Bổ sung các ca resume, lỗi từng ứng viên và cạnh tranh ghi. |

### Ranh giới từng module

| Thành phần | Sở hữu | Hợp đồng với bên gọi |
| --- | --- | --- |
| Screening | Tiêu chí, lịch sử quyết định và quy tắc chọn quyết định hiện hành. | Cho Reading biết cặp `candidate_id` và `screening_decision_id` nào hợp lệ, cùng số ứng viên chưa có quyết định. |
| Reading | Điều kiện cho phép đọc, chuẩn hóa nguồn, xác minh trích dẫn, kết quả Reading và `EvidenceRecord`. | Nhận ID đã định kiểu. Trả kết quả đã commit, lý do thiếu nguồn và ID evidence. |
| Workflow | Thứ tự gọi, chọn node và trạng thái lượt chạy. | Gọi public service. Đưa ID và status vào graph state. |
| API | Xác thực caller, kiểu JSON và ánh xạ lỗi sang HTTP. | Gọi public service. Kiểm thử HTTP qua router thật. |

Chiều phụ thuộc là `workflow → Reading.service → Screening.service` và `Reading.service → Runs / Approval / Search` qua hợp đồng công khai. Screening chỉ đọc dữ liệu nó cần từ Search theo các hợp đồng hiện có. Khi xây truy vấn chọn tập ứng viên, ưu tiên để Search cung cấp candidate ID theo plan qua public service và để repository Screening truy vấn bảng `screening_decisions` bằng tập ID đó. `domain.py` dùng kiểu Python, `ports.py` khai báo giao diện nguồn, `repository.py` chỉ truy cập bảng của module ở phần mới, còn service điều khiển giao dịch. Giữ workflow, HTTP và SDK ngoài domain. [Quy tắc triển khai module](module.md)

## 3. Chốt hợp đồng trước khi sửa graph

### 3.1. Screening cung cấp tập ứng viên cho Reading

Thêm các kiểu `IncludedCandidate` và `ScreeningHandoff` trong `module_screening/domain.py`. Thêm `get_reading_handoff()` trong `module_screening/service.py`. Hàm nhận session của transaction bên gọi, `caller_id`, `run_id`, `expected_plan_id` và `expected_plan_version`. Ghi rõ precondition trong docstring. Reading dùng hàm này trong transaction ngắn đã khóa run qua `runs.get_run(..., for_update=True)`. Hàm xác thực owner, run `SEARCHING` và A1 hiện hành trước khi đọc tập ứng viên. Bên gọi nội bộ và repository dùng chung session để các truy vấn tạo cùng một lần đọc nhất quán với các thao tác ghi theo khóa run.

```python
@dataclass(frozen=True)
class IncludedCandidate:
    candidate_id: UUID
    screening_decision_id: UUID


@dataclass(frozen=True)
class ScreeningHandoff:
    undecided_count: int
    included: tuple[IncludedCandidate, ...]
```

1. Lấy candidate ID theo plan A1 bằng hợp đồng công khai của Search. Có thể dùng `search.list_candidates()` rồi lọc đúng `plan_id` lúc đầu. Chỉ thêm public use case đọc riêng các ID của một plan khi cần bỏ chi phí tải các DTO của lịch sử.
2. Repository Screening nhận danh sách ID. Chọn tối đa một quyết định cho mỗi `candidate_id` theo `version DESC`, bằng `row_number()` hoặc PostgreSQL `DISTINCT ON`. Sau khi chọn quyết định mới nhất mới lọc `include`. Đếm ứng viên chưa quyết định từ chênh lệch tập ID ứng viên và tập ID đã có quyết định.
3. Giữ thứ tự duyệt ổn định theo thứ tự từ Search hoặc theo `candidate_id`. Nếu ứng viên có `include v1` và `exclude v2`, ứng viên đã được sàng lọc và không xuất hiện trong `included`. Nếu candidate chưa có quyết định, `undecided_count` tăng và Reading dừng.
4. Trong transaction đọc tiến độ, kiểm tra Search thuộc đúng `iteration` đã đạt `completed` hoặc `partial` và hiện không có attempt đang chạy. `get_search_progress()` hiện tự gọi `db.begin()`. Tách phần đọc thành hàm công khai `read_search_progress()` nhận transaction của bên gọi và để hàm hiện tại mở transaction rồi gọi lại hàm đó. Dùng `read_search_progress()` trong Reading để giữ chung khóa run với lần đọc Screening và tránh mở `db.begin()` lần hai trên cùng session. Áp dụng cổng Search ở đầu và cuối `read_all()`. Use case ghi từng candidate kiểm tra ngữ cảnh của chính candidate qua `_target()`, với `RunStatus.SEARCHING`. Khi Search hoặc tập `include` thay đổi trong lượt, lần đọc cuối chỉ trả hoàn tất nếu tất cả điều kiện vẫn đạt và mọi `include` mới đều có kết quả hiện hành. Nếu còn việc do thay đổi tập ứng viên, trả `blocked` với `reading_inputs_changed`. [Search service](../backend/app/module_search/service.py)

### 3.2. Reading công bố kết quả và tiến độ

Đặt DTO thuần Python trong `module_Reading/domain.py`. Lệnh `read_candidate_for_workflow()` nhận `caller_id`, `run_id`, `candidate_id`, `expected_plan_id`, `expected_plan_version`, `expected_screening_decision_id`, `FullTextProvider` và `ReadingAgent`. Dùng `session_factory: Callable[[], Session]` tại biên use case theo cách các service hiện có nhận dependency lưu trữ. Service trả `ReadingResultRef` sau khi commit. `get_reading_progress()` nhận phạm vi run/plan/iteration, xử lý transaction đọc và trả các quyết định còn chờ cùng các kết quả hiện hành. Loại kết quả có thể biểu diễn như sau.

```python
@dataclass(frozen=True)
class ReadingResultRef:
    id: UUID
    candidate_id: UUID
    screening_decision_id: UUID
    status: Literal["completed", "missing"]
    evidence_ids: tuple[UUID, ...]
    missing_code: Literal["full_text_unavailable", "no_matching_evidence"] | None
    missing_reason: str | None
```

`get_reading_progress()` trả số ứng viên chưa có quyết định, các cặp `(candidate_id, screening_decision_id)` còn chờ và các `ReadingResultRef` hiện hành. Chỉ dùng kết quả có cùng run, plan và quyết định mới nhất. Ví dụ, nếu A đã có kết quả cho `include v1` và quyết định hiện hành là `include v2`, tập còn chờ chứa `(A, id_v2)`. Nếu quyết định hiện hành thành `exclude`, A rời cả tập còn chờ lẫn tập bàn giao. Lịch sử Reading vẫn truy được bằng ID kết quả.

| Hợp đồng | Ví dụ hợp lệ | Ví dụ cần từ chối |
| --- | --- | --- |
| `completed` | Có một hoặc nhiều ID evidence của cùng kết quả. `missing_code` và `missing_reason` là `None`. | `completed` với danh sách evidence rỗng. |
| `missing` do nguồn | `evidence_ids=()` và `missing_code="full_text_unavailable"`, có lý do. | Timeout được lưu thành thiếu toàn văn. |
| `missing` sau khi đọc | `evidence_ids=()` và `missing_code="no_matching_evidence"`, kèm `missing_reason` hợp lệ từ agent. | Proposal trả đồng thời evidence và lý do thiếu. |
| Ngữ cảnh hiện hành | Candidate thuộc run/plan đã duyệt, quyết định hiện hành trùng ID và là `include`. | Candidate từ plan cũ, caller khác, A1 bị thay thế hoặc `include v1` đã có quyết định `v2`. |

`ReadingAgent` chỉ nhận context đã định kiểu. `PassageIndex` giữ locator gốc, service kiểm tra `passage_id`, excerpt và ID câu hỏi con trước khi ghi. Chuỗi `source_verified` nghĩa là đã đối chiếu trích dẫn với nguồn. Việc đánh giá mức hỗ trợ câu hỏi thuộc Gap Check và reviewer.

## 4. Triển khai lưu trữ và resume trong Reading

### 4.1. Schema và migration

Kết quả rỗng hợp lệ cần một bản ghi riêng để phân biệt bài đã đọc với bài chưa xử lý. Thêm `ReadingResult` trong `module_Reading/models.py` và một revision Alembic mới trong `backend/app/alembic/versions/`. Head trong cây file đã đọc là `c19b7904ce72`. Xác nhận lại bằng `alembic heads` trước khi tạo revision và kiểm tra `alembic current` trên PostgreSQL kiểm thử sau khi upgrade.

| Dữ liệu | Ràng buộc đề xuất |
| --- | --- |
| `reading_results.id`, `created_at` | UUID khóa chính và timestamp có timezone. |
| `run_id`, `plan_id`, `plan_version`, `candidate_id`, `screening_decision_id` | FK đến run, plan, candidate và quyết định. `plan_version` là số nguyên dương. Unique `(run_id, plan_id, candidate_id, screening_decision_id)`. Service kiểm tra các FK đều thuộc cùng ngữ cảnh. |
| `status`, `missing_code`, `missing_reason` | `CHECK` chỉ cho phép hai trạng thái trong hợp đồng. Với `missing`, kiểm tra tường minh `missing_code IS NOT NULL` và `missing_reason IS NOT NULL`, rồi kiểm tra code và lý do sau trim. Với `completed`, code và lý do là `NULL`. |
| `source_hash` | Hash bản nguồn nếu đã tải được toàn văn và có kết quả parse, bắt buộc với `completed` hoặc `no_matching_evidence`. `NULL` được phép cho `full_text_unavailable`. URL và version khi có evidence tiếp tục nằm ở `evidence_records`. |
| `evidence_records.reading_result_id` | FK nullable và có index. Evidence từ lần chạy workflow gắn vào đúng kết quả. Bản ghi cũ và evidence thủ công giữ được khả năng đọc với `NULL`. |
| `evidence_records.subquestion_ids` | JSONB nullable, lưu danh sách ID câu hỏi con đã xác minh cho evidence do agent tạo. `NULL` biểu thị dữ liệu cũ hoặc evidence thủ công. Service kiểm tra danh sách có phần tử, loại trùng theo thứ tự và kiểm membership theo plan đã duyệt. |

Thêm index phục vụ truy vấn theo phạm vi run/plan nếu chưa được unique index đáp ứng. Khóa duy nhất phân biệt mỗi quyết định mới cho cùng candidate. Lượt gọi lại cùng quyết định dùng kết quả đã lưu kể cả khi không có evidence. Một quyết định `include` mới mở lượt Reading mới. Với mốc này, nguồn được chốt theo lần xử lý thành công của quyết định, hash lưu để truy xuất. Việc tự tải lại theo lịch hoặc làm mới nguồn là chính sách của lượt nghiên cứu sau. `iteration` hiện là ngữ cảnh chạy Search và workflow. Khóa kết quả Reading dựa trên ứng viên/quyết định trong plan, nên lượt Search tiếp theo có thể dùng lại kết quả nếu các ID vẫn trùng.

Giữ hợp đồng công khai `EvidenceResponse` và `AgentEvidenceResponse` trong đợt nối workflow. Mapper đọc/ghi kết quả mới trả DTO thuần Python sau khi flush, service chỉ trả cho bên gọi sau commit. Cột `reading_result_id` cho phép truy ngược chính xác một batch. Kiểm tra invariant số lượng evidence bằng service và test rollback vì `CHECK` trên một hàng kết quả không xác minh được số hàng con.

### 4.2. Ba pha xử lý một candidate

1. **Đọc ngữ cảnh và kết quả cũ.** Mở session và transaction ngắn. Khóa run theo `_target()` và so sánh `expected_plan_id`, `expected_plan_version`, `expected_screening_decision_id` với hiện hành. Đọc `reading_results` theo khóa unique. Nếu đã có kết quả, trả DTO từ DB và bỏ qua I/O. Nếu chưa có, giữ snapshot bất biến gồm `run_version`, plan, quyết định và thông tin paper cần cho nguồn, rồi đóng transaction và session.
2. **I/O bên ngoài transaction.** Dùng `run_in_threadpool` cho `FullTextProvider.fetch()` và parse JATS/PDF như code hiện tại. Dựng `PassageIndex`, await `ReadingAgent.propose()`, rồi xác minh toàn bộ proposal bằng cùng logic của `_save_agent_proposal()` được tách thành bước kiểm tra và bước ghi. Kết quả kiểm tra nên giữ `(locator, excerpt, subquestion_ids)`. Với `full_text_unavailable` từ provider hoặc parser hiện tại, chuẩn bị `missing`. Với proposal hợp lệ có `missing_reason`, chuẩn bị `no_matching_evidence`. Với lỗi mạng, timeout, lỗi parse cấu trúc, schema sai hoặc proposal bị từ chối, trả lỗi kỹ thuật và giữ ứng viên để retry.
3. **Kiểm tra lại và ghi nguyên tử.** Mở session mới, khóa run, gọi lại `_target()` và so sánh snapshot cũ với ngữ cảnh hiện hành. Khác run version, plan, quyết định hoặc danh tính nguồn của paper thì báo `ReadingConflict`. Nếu ngữ cảnh còn hiệu lực, đọc kết quả lần nữa dưới khóa. Khi worker khác đã commit, trả lại kết quả đó. Nếu chưa có, ghi một `ReadingResult`, ghi toàn bộ `EvidenceRecord` kèm FK và trả DTO sau commit. Một lỗi ghi bất kỳ rollback cả kết quả Reading và mọi evidence của batch.

Đặt quản lý session và phạm vi transaction trong service. Mỗi hàm DB đồng bộ mở và đóng session bên trong cùng lần gọi threadpool. Repo thực hiện select, insert và flush qua session được cấp. Có thể tái sử dụng `runs.get_run(..., for_update=True)` vì Screening cũng khóa cùng run trước khi ghi quyết định. Giữ unique constraint làm hàng rào DB. Với hai lượt cùng bắt đầu khi chưa có kết quả, cả hai có thể tải nguồn và gọi LLM, nhưng chỉ một batch được commit. Kiểm thử chạy lại tuần tự phải chứng minh không gọi lại provider cho kết quả đã lưu. Kiểm thử đồng thời phải chứng minh chỉ có một batch bằng hai connection PostgreSQL riêng.

### 4.3. Vị trí code theo trách nhiệm

| File | Thay đổi dự kiến |
| --- | --- |
| `module_search/service.py` | Cho phép đọc tiến độ trong transaction đã có thông qua hợp đồng công khai, giữ hành vi của `get_search_progress()` với các caller hiện hành. |
| `module_screening/domain.py`, `service.py`, `repository.py` | DTO handoff, use case kiểm tra plan/quyền, truy vấn latest theo version. |
| `module_Reading/domain.py` | Kiểu tiến độ/kết quả, quy tắc trạng thái và phân loại lỗi Reading nội bộ. |
| `module_Reading/service.py` | `get_reading_progress()`, `read_candidate_for_workflow()` và xử lý chuẩn bị/xác minh nguồn dùng chung. Giữ các điểm vào hiện có cho API. |
| `module_Reading/models.py`, `repository.py` | Bảng kết quả, quan hệ với evidence, tìm theo phạm vi/khóa và ghi từng batch trong transaction do service sở hữu. |
| `module_Reading/ports.py`, `adapters/` | Tái sử dụng `FullTextProvider` và `ReadingSources` cho Europe PMC JATS/arXiv PDF. |
| `module_Reading/schemas.py`, `router.py` | Tiếp tục dùng DTO HTTP hiện hành. Nếu persist cả `subquestion_ids` ở endpoint agent, kiểm tra lại phản hồi và quyền bằng test hiện có. |
| `app/alembic/versions/` | Revision mới. `env.py` đã nạp metadata của Reading. |

## 5. Nối vào LangGraph sau khi use case Reading qua kiểm thử

1. **Lắp dependency ở `workflow/steps.py`.** Bổ sung `reading_provider: FullTextProvider | None` và `reading_agent: ReadingAgent | None` vào `ServiceSteps.__init__()`. Caller tạo `ReadingSources()` và `ReadingAgent(llm)` từ LLM chung đang được quản lý tại điểm vào. Fixture inject provider/agent kiểm thử. Thiếu dependency khi còn ứng viên cần xử lý thì trả `blocked` với mã `reading_llm_unavailable` hoặc `reading_provider_unavailable`. Lượt chưa tới Reading, lượt không có ứng viên hoặc lượt đã có đủ kết quả có thể hoàn tất mà không cần gọi các dependency này. Điểm vào nghiệm thu là hàm `run_workflow()` hiện có, với một `ServiceSteps` được lắp đủ dependency trong test hoặc script gọi thử. API hiện có tiếp tục phục vụ các thao tác từng module. CLI hoặc endpoint vận hành workflow là một mốc lắp điểm vào riêng.
2. **Thêm `read_all()` vào `Steps` và `ServiceSteps`.** Nhận `run_id`, `PlanRef`, `iteration`, `actor_id`. Gọi `Reading.get_reading_progress()` với `caller_id=actor_id`. Chỉ gọi use case cho các cặp ID còn chờ theo thứ tự ổn định. Xử lý tuần tự trong mốc này. Khi có lỗi kỹ thuật ở một candidate, dừng lượt ở candidate đó, trả ID/mã lỗi và giữ kết quả đã commit từ các candidate trước. Dùng retry giới hạn hiện có trong agent. Sau cùng, đọc lại tiến độ từ PostgreSQL và chỉ trả hoàn tất khi tập `include` hiện hành khớp các kết quả được bàn giao. Ánh xạ Search đang chạy, Screening còn ứng viên chưa quyết định và `ReadingConflict` sang `blocked`, kèm mã riêng để đọc log/test. Ánh xạ lỗi provider, parser hoặc LLM sang `failed`. Với xung đột, lượt sau dựng lại từ DB theo Screening hiện hành.
3. **Thêm hợp đồng graph state ở `workflow/state.py`.** Dùng `NotRequired` cho `reading_status: Literal["completed", "empty", "blocked", "failed"]`, `reading_result_ids: list[UUID]`, `evidence_ids: list[UUID]`, `reading_missing_candidate_ids: list[UUID]` và ID/mã lỗi tùy chọn khi dừng. `completed` nghĩa là đã xử lý mọi `include`, kể cả khi tất cả đều có kết quả `missing`. `empty` nghĩa là Screening đã xong và tập `include` rỗng. State mang con trỏ, bảng Reading lưu chi tiết kết quả. `evidence_ids` chỉ chứa các evidence của tập hiện hành vừa đối chiếu.
4. **Đăng ký node tại `workflow/nodes.py`.** Node dùng `PlanRef` lấy từ state, gọi `steps.read_all()` rồi cập nhật `stage=RunStage.READING` cùng kết quả. Bổ sung nhánh `reading_blocked` và `reading_failed` trong `stop()` để không rơi vào `unsupported_transition`. Đặt `read_all()` và `_target()` làm vị trí kiểm tra dữ liệu. Node chỉ điều phối và ánh xạ kết quả. `stage` trong graph là thông tin của lượt gọi. Giữ việc đổi `RunStatus` và tạo `RunEvent` ở module Runs khi có use case tương ứng.
5. **Nối cạnh tại `workflow/graph.py` và `transitions.py`.** Đổi `ENTRY_NODES["reading"]` thành `"reading"`. `after_screening()` giữ điều kiện Screening `completed`. Thêm `after_reading()` định tuyến `completed`/`empty` đến `END` và `blocked`/`failed` qua `stop`. `START → reading` vẫn dùng đường `derive_entry()` khi resume. Mỗi lần resume đọc tiến độ do Reading sở hữu. Gap Check sẽ sử dụng một cạnh riêng khi được triển khai.

Ví dụ khung node sau khi đã chốt DTO trả về của `Steps`.

```python
async def reading(state: WorkflowState) -> dict:
    result = await steps.read_all(
        state["run_id"],
        PlanRef(state["plan_id"], state["plan_version"]),
        state["iteration"],
        actor_id=actor_id,
    )
    return {
        "stage": RunStage.READING,
        "reading_status": result.status,
        "reading_result_ids": list(result.result_ids),
        "evidence_ids": list(result.evidence_ids),
        "reading_missing_candidate_ids": list(result.missing_candidate_ids),
        "reading_error_code": result.error_code,
        "reading_error_candidate_id": result.error_candidate_id,
    }
```

`reading_error_code` và `reading_error_candidate_id` lần lượt là `str | None` và `UUID | None`. Với lượt lỗi kỹ thuật, kết quả từng candidate đã commit vẫn có thể đọc lại từ Reading. Chỉ bàn giao danh sách evidence cho bước sau khi `reading_status` là `completed` hoặc `empty`, và kiểm tra lại hiệu lực ở điểm vào bước sau nếu Screening thay đổi kể từ lần trả kết quả.

Với ví dụ ở mục 1, state chứa `reading_result_ids=[result_a, result_b]`, `evidence_ids=[evidence_a]` và `reading_missing_candidate_ids=[candidate_b]`. Nếu cả A và B đều có kết quả `missing`, trạng thái vẫn là `completed` và `evidence_ids=[]`. Nếu Screening chỉ có `exclude` và `uncertain`, trạng thái là `empty` và cả ba danh sách đều rỗng. Gap Check sẽ dùng các ID kết quả để phân biệt các trường hợp này khi đọc lại.

## 6. Kiểm thử theo thứ tự trong `module.md`

| Mốc | Lớp kiểm thử | Điều cần chứng minh |
| --- | --- | --- |
| 1 | Schema và quy tắc Screening | Candidate đúng plan với `include v1` được chọn. `include v1 → exclude v2` bị loại khỏi tập Reading. `include v1 → include v2` trả ID của v2. Có ca `uncertain`, chưa quyết định, plan cũ, caller khác. |
| 2 | Schema và quy tắc Reading | Hai kết quả hợp lệ `completed` và `missing`. Từ chối state kết hợp sai, passage ID lạ, excerpt không khớp và `sq` ngoài plan. Kiểm thử cả plan cũ dùng danh sách câu hỏi chuỗi theo logic nhận dữ liệu đã có trong `ReadingContext`. |
| 3 | PostgreSQL và Alembic | Nâng từ schema hiện hành với evidence cũ, đọc lại bản ghi cũ và null ở cột mới. Kiểm tra unique, FK và `CHECK` qua thao tác sai. Ép ghi evidence thứ hai lỗi và xác nhận không còn batch dở bằng session khác. |
| 4 | Public service và I/O | JATS trả paragraph/section, PDF trả page. Kiểm tra đúng hash, UUID, `plan_version` là số nguyên, `subquestion_ids` là mảng chuỗi khi có. Kiểm tra `missing` do không có nguồn và do không thấy trích dẫn. Timeout, XML/PDF lỗi và proposal sai để candidate còn chờ. |
| 5 | Thay đổi trong lúc xử lý | Cho fake agent tạm dừng, ghi quyết định Screening mới bằng session khác rồi cho agent hoàn tất. Kỳ vọng proposal bị từ chối và không có evidence mới cho quyết định cũ. Lặp với A1/plan hoặc run thay đổi. Chạy thêm tình huống hai kết nối cạnh tranh ghi để xác nhận một kết quả commit. |
| 6 | Graph bằng `FakeSteps` | `completed` của Screening một lần gọi Reading. `failed`/`blocked`/`over_budget` không gọi Reading. Resume tại `reading` không gọi lại Planning/Search/Screening. Node Reading trả đúng kiểu, `stop_reason` giữ nguyên giai đoạn lỗi. |
| 7 | Graph + PostgreSQL | Mở rộng test B6 hoặc viết test kế bên theo kịch bản mục 7. Đọc lại quyết định, kết quả và evidence bằng session mới. Chạy lại graph, kiểm tra count provider/LLM và ID không đổi đối với các kết quả hiện hành. |
| 8 | API đang sử dụng | Qua router thật, kiểm tra evidence thủ công và agent, `201` có evidence, `200` với danh sách rỗng, `409` khi thiếu `include`, `404` với caller khác. Kiểm tra JSON thô trước khi parse DTO. Kiểm tra `503` khi thiếu LLM, `504` timeout và mapping `502` theo lỗi thực tế từ agent/provider. |

Ưu tiên fixture nguồn cố định cho test lặp được. PostgreSQL test hiện dùng một connection với outer transaction và savepoint cho từng session trong `RunsApiTest`. Dùng fixture đó cho đọc lại từng session trong cùng kịch bản. Ca xác nhận commit giữa hai kết nối và cạnh tranh ghi cần DB/schema kiểm thử riêng với dữ liệu seed đã commit, vì connection thứ hai không nhìn thấy dữ liệu trong outer transaction chưa commit của fixture B6.

Các lệnh chạy sau khi triển khai, từ thư mục gốc. Trỏ `DATABASE_URL` vào PostgreSQL kiểm thử trước khi chạy migration. Cấu hình backend đọc biến môi trường hoặc `backend/.env`; dùng thư mục `backend/` để chạy `uv` với đúng project.

```powershell
Set-Location backend
uv run alembic heads
uv run alembic upgrade head
uv run alembic current
uv run pytest tests/test_workflow_search.py tests/test_reading_agent.py -q
uv run pytest tests/integration/test_runs_api.py -k 'workflow or reading' -q
uv run pytest -q
```

## 7. Kịch bản nghiệm thu đầu-cuối

1. Tạo run bằng `POST /api/v1/runs`. Gọi `run_workflow(run_id, actor_id=..., steps=...)`, kiểm tra `approval_outcome="pending"` và số lần gọi provider Reading bằng 0.
2. Duyệt A1 bằng `POST /api/v1/approvals/{approval_id}/decision` với `snapshot_id` đã trả và `decision="approve"`. Dùng fixture Search trả ba candidate của ví dụ mục 1. Chạy luồng liên tục từ Search qua Screening đến Reading cho ca chính. Với ca `include → exclude` riêng, chạy Search bằng public service trước, ghi hai quyết định bằng API Screening theo thứ tự, rồi dựng graph mới để kiểm tra Reading dùng quyết định mới nhất.
3. Dựng `ServiceSteps` mới và gọi lại workflow. Đọc `GET /api/v1/runs/{run_id}/search/candidates`, rồi `GET /api/v1/runs/{run_id}/screening/candidates/{candidate_id}/decisions`. Từ DB kiểm tra cùng `run_id`, đúng `plan_id`, đúng ID quyết định và đúng `candidate_id` trên mỗi bản ghi Reading.
4. Đọc `GET /api/v1/runs/{run_id}/evidence`. Kiểm tra bằng JSON thô rằng `id`, `candidate_id`, `plan_id` là chuỗi UUID, `plan_version` là số nguyên, `source_hash` là SHA-256 dạng hex, `locator` khớp JATS/PDF, `excerpt` là chuỗi khớp fixture và `verification_status="source_verified"`. Dùng session mới đối chiếu `reading_result_id`, `subquestion_ids` và kết quả `missing` của B. State cuối có `reading_status="completed"` và cùng danh sách evidence với tập ID của batch hiện hành.
5. Gọi lần ba bằng graph và session mới. Kỳ vọng ID kết quả, ID evidence và số lần gọi Search, Screening, full-text và Reading LLM giữ nguyên. Với biến thể A đã commit và B timeout, lượt gọi thứ hai ở Reading chỉ thực hiện lại B. Với biến thể reviewer đổi A thành `exclude`, lần đọc tiến độ tiếp theo bỏ A khỏi danh sách bàn giao hiện hành. Evidence cũ vẫn đọc được qua lịch sử API.
6. Sau suite kiểm thử, chạy một lượt trên DB kiểm thử với nguồn Europe PMC hoặc arXiv và LLM cấu hình thật khi có quyền truy cập. Chọn bài có toàn văn hợp lệ, lưu `run_id`, `candidate_id`, `screening_decision_id`, mã kết quả, hash/locator và ID evidence thực tế để đối chiếu. Nếu nguồn không trả toàn văn hoặc provider lỗi, ghi nhận chính xác mã quan sát và ca còn thiếu. Không dùng kết quả fixture làm bằng chứng chạy nguồn thật.

## 8. Trình tự giao việc và điều kiện đóng mốc

| Gói thay đổi | Phạm vi | Điều kiện để chuyển bước |
| --- | --- | --- |
| 1. Baseline và Screening handoff | Ghi nhận diff stage hiện tại, chốt bộ thay đổi Planning/Reading làm nền, thêm DTO và truy vấn theo latest Screening. | B6 và ca `include → exclude` kiểm chứng trên PostgreSQL. |
| 2. Reading có kết quả lưu trữ | Kiểu nội bộ, ORM, migration, public service, xác minh nguồn, rollback và đọc lại từ DB. | Ca `completed`, `missing`, lỗi kỹ thuật, resume, stale decision và cạnh tranh ghi qua kiểm thử. API đọc/ghi evidence hiện có qua hồi quy. |
| 3. Điều phối Screening → Reading | Injection, `read_all()`, graph state, node và cạnh. | Test hai đường vào Reading, kiểm đúng ID giữa các module và chạy lại không tạo bản ghi trùng. |
| 4. Nghiệm thu | Kiểm tra suite backend, migration trên DB kiểm thử và chạy thử nguồn thật theo mục 7 khi có cấu hình. | Ghi commit được test, revision DB, lệnh, kết quả thực tế và các ca chưa xác minh. Dùng `reading_result_ids`, `evidence_ids` và thông tin nguồn thiếu để thiết kế bước kế tiếp. |

- [x] Screening và Reading có hợp đồng rõ kiểu, quyền, plan/version và lỗi, kèm ca dữ liệu hợp lệ và bị từ chối.
- [x] ORM và migration chạy trên PostgreSQL kiểm thử. Có kết quả đọc lại theo ID, kiểm tra ràng buộc và rollback.
- [x] Router thật giữ hợp đồng HTTP/JSON. `run_workflow()` đi được từ B6 sang Reading và resume được dựa trên DB.
- [x] Reading có thể xử lý riêng bằng public service. Workflow gọi qua service. Repository và ORM của Reading nằm trong module Reading.
- [x] Tập kết quả bàn giao khớp quyết định `include` hiện hành và phân biệt được bài thiếu nguồn, bài đọc không thấy evidence và lỗi cần thử lại.


## 9. Kết quả nghiệm thu ngày 2026-12-14

Triển khai trên working tree dựa trên `21f260f` và các thay đổi Planning/Reading đã stage. Alembic trên database kiểm thử `deep_research_reading_d6757c4` xác nhận revision `d6757c409e12`.

### Kiểm thử PostgreSQL

Chạy từ thư mục `backend/` với Python của `.venv` và `DATABASE_URL` trỏ vào DB kiểm thử. `alembic heads` và `alembic current` cùng báo `d6757c409e12`. `python -m pytest -q --tb=short` qua **106 test và 23 subtest** sau khi sửa ca kiểm thử để mỗi worker dùng một kết nối PostgreSQL riêng. Suite xác nhận hai worker nhận cùng kết quả và chỉ ghi một batch, evidence cũ vẫn đọc được sau migration, lỗi ghi evidence thứ hai rollback cả batch, và resume chỉ đọc lại ứng viên còn thiếu kết quả.

### Europe PMC và Groq

Lượt nghiệm thu dùng query cố định `PMCID:PMC4383902 AND SRC:MED` và chế độ Screening `fixed` để tạo đầu vào lặp lại được. Search, tải JATS và Reading LLM dùng provider thật. Search và Reading đều trả `completed`. Lần gọi lại qua `run_workflow()` trả cùng ID kết quả và evidence.

| Trường | Giá trị đã đọc lại |
| --- | --- |
| Run | `0362829a-f911-418f-b41e-a0200bf85d03` |
| Candidate | `82b716de-beec-4021-8113-746c6310a364` |
| Quyết định Screening | `e52b5fc0-c9f1-45fd-b402-85c461676e19` |
| Reading result | `697c0422-154f-4973-a176-95597bd9eab3` |
| Evidence | `2fb1052e-6831-4ba8-8abe-be4f4f4a1afc` |
| SHA-256 | `9d3251975635b9174463e497034b945e14d52e51a682f424f7d430b4c237618f` |
| Locator | `jats_paragraph`, đoạn 1, mục `BACKGROUND` |

Lượt arXiv `62f39c8c-7fb7-46ed-b653-8087a7a184ed` trên DB kiểm thử dừng ở `search_failed` với ba attempt `rate_limited`, `timeout`, `timeout`. Nhánh PDF được kiểm thử bằng fixture. Lượt thử đầu tạo run `cb95fd90-4d31-4d64-ac2b-9b17331282c7` trong DB mặc định do cache cấu hình. Các lượt sau đặt lại cache trước khi khởi tạo engine.
