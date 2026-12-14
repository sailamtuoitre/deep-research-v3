# Kế hoạch xây dựng frontend Deep Research V3

## 0. Triển khai theo bộ thiết kế

Bố cục lấy từ sáu ảnh PNG trong [thư mục thiết kế](design/). Bản HTML là bản tham chiếu để đối chiếu các màn hình ở chiều rộng 1280 px. Dùng [design tokens](design/design-tokens.md) để triển khai CSS và lấy nội dung nghiên cứu từ API. Các mã ngắn trong giao diện có thể rút gọn để hiển thị, còn liên kết và request dùng UUID đầy đủ.

| Mẫu | Route và file giao diện đề xuất | Nối dữ liệu và kiểm tra theo mẫu |
| --- | --- | --- |
| [Chi tiết run](design/detail-run.png) | `/runs/:runId`, `RunDetailPage.tsx` | Header gồm breadcrumb, câu hỏi và chip run, thanh chín bước, thẻ cần hành động, bốn thẻ tóm tắt và cột hoạt động. Đọc `status`/`stage`, approval A1/A2 hiện hành và artifact đã lưu. Chỉ đánh dấu bước hoàn tất khi có trạng thái hoặc artifact tương ứng. Nếu bước chưa chạy hoặc chưa biết kết quả, thể hiện rõ trạng thái đó. |
| [Duyệt A1](design/A1.png) | `/runs/:runId/approvals/a1`, `A1ReviewPage.tsx` và `ApprovalPanel.tsx` | Cột trái hiển thị câu hỏi con, tiêu chí và truy vấn theo nguồn từ snapshot. Cột phải hiển thị phiên bản, hiệu lực và ba quyết định. Dùng `approval_id` cùng `snapshot_id`; yêu cầu lý do cho `request_revision` và `reject`. Khi nhận 409, đọc lại snapshot và giữ phần lý do đã nhập để người dùng xem xét lại trước khi gửi. |
| [Sàng lọc](design/screening.png) | `/runs/:runId/sources`, `SourcesPage.tsx` | Ghép ứng viên của plan đang xem với quyết định theo `candidate_id`. Cột Nguồn lấy từ `provenance`, cột Căn cứ từ `criterion_ids`. Tính số lượng từ quyết định hiện hành của từng ứng viên, có trạng thái chưa sàng lọc riêng. Lọc dữ liệu đã tải; với API hiện tại, giới hạn số request đọc quyết định đồng thời và hiện lỗi theo ứng viên. |
| [Reading](design/Reading.png) | `/runs/:runId/evidence`, `EvidencePage.tsx` | Bảng dùng `EvidenceResponse` và metadata bài từ candidate. Chọn evidence mới tải toàn văn theo `candidate_id`. Ghép JATS theo đoạn và section, PDF theo trang. Chỉ tô trích đoạn khi hash và locator khớp, đồng thời tìm thấy trích đoạn trong nội dung trả về. Nếu nguồn thay đổi, vẫn hiển thị trích đoạn đã lưu và báo không đối chiếu được với bản đang mở. |
| [Gap Check](design/gap-check.png) | `/runs/:runId/gap-check`, `GapCheckPage.tsx` | Dùng `iteration`, `coverage`, `missing_evidence`, `contradictions`, `budget_used`, `reason` và `next_action` từ assessment đúng plan. Thẻ theo `next_action` dẫn đến snapshot A2 khi có yêu cầu hiện hành. Dữ liệu hiện tại hỗ trợ coverage dạng phần trăm và ngân sách đã dùng. |
| [Báo cáo](design/report.png) | `/runs/:runId/report?version=N`, `ReportPage.tsx` | Hiển thị trạng thái, phiên bản, kết quả chính từ `content.findings`, giới hạn và tài liệu tham khảo từ cùng response. Mỗi mã trích dẫn liên kết bằng `evidence_id`. Lấy tiêu đề run và bổ sung tên bài, tác giả, DOI từ metadata nếu có. Liên kết phiên bản giữ nguyên khi tải lại. |

### Chi tiết thiết kế cần API bổ sung

| Chi tiết | Cách làm với API hiện tại | Phần cần bổ sung để khớp thiết kế |
| --- | --- | --- |
| Breadcrumb Runs, nút Hủy run và cột Hoạt động | Breadcrumb trở về trang tạo hoặc mở run theo UUID. Có thể hiện các mốc đã lưu có timestamp, đặt tên rõ theo dữ liệu đang hiển thị. | API danh sách run nếu cần trang lịch sử, API hủy nếu cần nút hủy, API đọc event theo run nếu cần timeline đầy đủ. |
| Cột Người quyết định và số liệu Screening | GET lịch sử từng ứng viên có `actor_id` và `version`. Cột nguồn quyết định chỉ hiển thị khi API cung cấp provenance phù hợp. | Bổ sung DTO đọc provenance `manual/agent/rule` và prompt version khi có. Chỉ thêm endpoint tổng hợp nếu số request theo ứng viên ảnh hưởng thực tế. |
| Cột câu hỏi con và khối Không đọc được | Evidence API trả locator, excerpt và `source_verified`. Một ứng viên không có evidence có thể chưa chạy Reading hoặc không có đoạn phù hợp. | API đọc kết quả Reading đã lưu theo run/plan, kèm trạng thái từng ứng viên và liên kết câu hỏi con nếu đã được xác định. |
| Bảng coverage chi tiết, links mâu thuẫn và ngân sách tối đa | Hiện số liệu tổng, mô tả mâu thuẫn và danh sách thiếu theo assessment. | DTO theo câu hỏi con có ID, evidence liên quan và ngân sách tối đa để dựng bảng và các tỷ lệ như mẫu. |
| Bộ chọn phiên bản báo cáo | Hiện bản mới nhất và hỗ trợ mở phiên bản cụ thể bằng URL hoặc ô nhập số phiên bản. | API liệt kê phiên bản theo run để dựng dropdown có số phiên bản, trạng thái và thời điểm chính xác. |

### Các màn hình cần bổ sung vào luồng

- Trang `/` dùng cùng header, màu và nút theo thiết kế để nhập câu hỏi mới hoặc mở run bằng UUID. Thao tác tạo plan bắt đầu từ trang chi tiết run.
- Dùng lại bố cục hai cột của A1 cho `/runs/:runId/approvals/a2`. Cột trái đổi thành assessment, danh sách bằng chứng và giới hạn từ snapshot A2. Cột phải giữ form quyết định. Đây là bố cục đề xuất cho bước chưa có ảnh riêng.

### Thứ tự dựng giao diện

1. **FE-01 và FE-02** triển khai `tokens.css`, `labels.ts`, header, breadcrumb, thẻ, nút, chip và thanh chín bước ngay trong luồng tạo/mở run → chi tiết → A1. Kiểm tra vòng ghi và đọc lại trên API thật trước khi mở rộng.
2. **FE-03** thêm bảng Screening, bộ lọc và trạng thái thiếu quyết định. Dùng cùng số liệu đã tải để dựng thẻ Screening ở trang chi tiết khi dữ liệu cùng phạm vi.
3. **FE-04** dựng Reading và Gap Check thành hai màn hình riêng. Nối Reading với Gap Check bằng ID bằng chứng mà assessment trả về và nối Gap Check tới trang A2. Kiểm tra locator JATS/PDF, nhánh `proceed` và `create_draft`.
4. **FE-05** dựng báo cáo, liên kết trích dẫn quay lại Reading và đọc phiên bản theo URL. Kiểm tra cả `draft` và `reviewed`.
5. **FE-06** dùng khi có hợp đồng backend cho thao tác điều khiển workflow. Chỉ mở các điều khiển có API và trạng thái xử lý tương ứng.

Ở mỗi mốc, đối chiếu ảnh chụp frontend với thiết kế desktop và kiểm tra thêm ở 390 px. Cột xếp dọc, bảng và thanh bước cuộn trong vùng riêng. Kiểm tra Tab, focus, nhãn lỗi, trạng thái tải/rỗng và nút gửi quyết định lúc đang chờ phản hồi. Nghiệm thu dữ liệu bằng run thật trên backend local đã migrate.

## 1. Mục tiêu MVP

Người dùng chạy ứng dụng trên máy cá nhân, nhập câu hỏi nghiên cứu, xem và quyết định ở A1, theo dõi các bước xử lý nguồn, xem xét snapshot bằng chứng ở A2 và mở báo cáo. Mốc đầu tiên giao một luồng nhỏ nhưng chạy được từ trình duyệt đến PostgreSQL: tạo run → tạo plan → duyệt A1 → tải lại trang và đọc lại kết quả.

Kế hoạch dựa trên checkout `375f237`, theo quy ước trong [AGENTS.md](../../AGENTS.md). Các API bên dưới được đối chiếu với mã nguồn. Tiêu chí nghiệm thu là công việc cần thực hiện khi xây frontend.

## 2. Kiến trúc đề xuất

- Đặt ứng dụng tại `frontend/`, dùng React, TypeScript, Vite và React Router. Dùng CSS thường và một lớp gọi API bằng `fetch`. Mỗi màn hình giữ trạng thái biểu mẫu và trạng thái request của mình.
- Khi phát triển, trình duyệt gọi đường dẫn tương đối `/api/v1`. Vite proxy chuyển tiếp đến FastAPI tại `127.0.0.1:8000`. Backend tiếp tục quản lý PostgreSQL, migration, provider và quy tắc chuyển bước.
- Chạy local bằng `local_owner_id` do backend cấu hình. Giữ frontend và API trên loopback. Khóa Groq và chuỗi kết nối DB chỉ đặt ở backend. Đăng nhập và phân quyền nhiều người dùng để ngoài MVP.
- Sau thao tác ghi, đọc lại trạng thái từ API. Nếu người dùng chạy workflow bên ngoài trình duyệt, giao diện có nút làm mới. Chỉ thêm polling có điều kiện khi có đường đọc trạng thái thực thi phù hợp. SSE, hàng đợi riêng và triển khai công khai để sau MVP.

## 3. Màn hình và hợp đồng API

Các đường dẫn trong bảng có prefix `/api/v1`. `{r}` là `run_id`, `{c}` là `candidate_id`. Các hàm TypeScript dưới đây là tên đề xuất.

| Màn hình hoặc tác vụ | Hàm frontend và API hiện có | Dữ liệu bàn giao |
| --- | --- | --- |
| Trang đầu, `/` | `createRun(question)` → `POST /runs` với `{question}`. Mở run cũ bằng UUID qua `getRun(runId)` → `GET /runs/{r}`. | Dùng `RunResponse.id` để điều hướng đến `/runs/:runId`. API Runs hiện có tạo và đọc theo ID. MVP dùng ô mở theo UUID và nút sao chép liên kết. |
| Tổng quan và plan, `/runs/:runId` | `getRun()`, `createPlan()` → `POST /runs/{r}/plans`, `listPlans()` → `GET /runs/{r}/plans`. | Hiển thị `status`, `stage`, `state_version` và nội dung plan theo phiên bản. |
| Duyệt A1 và A2 | `requestApproval()` → `POST /runs/{r}/approvals` cho A1 hoặc `POST /runs/{r}/approvals/a2` cho A2. `listApprovals()` → `GET /runs/{r}/approvals?gate=A1\|A2` với đúng một giá trị gate. `submitDecision()` → `POST /approvals/{approval_id}/decision`. | Hiển thị snapshot đúng phiên bản, chỉ cho quyết định khi yêu cầu còn hiện hành và đang chờ. Gửi `snapshot_id`, `decision` và `reason` khi từ chối hoặc yêu cầu sửa. |
| Nguồn và Screening, `/runs/:runId/sources` | `startSearch()` → `POST /runs/{r}/search` sau A1. `listAttempts()` và `listCandidates()` đọc `GET /runs/{r}/search/attempts` và `/search/candidates`. `getCriteria()` → `GET /runs/{r}/screening/criteria`. `listDecisions()` và `saveDecision()` dùng GET/POST `/runs/{r}/screening/candidates/{c}/decisions`. | Từ ứng viên lấy `candidate_id` để mở chi tiết và lịch sử quyết định. Hiển thị tiêu chí, lý do và provenance của Screening. Phân biệt Search hoàn tất, một phần, rỗng và lỗi theo dữ liệu trả về. |
| Reading và Gap Check, `/runs/:runId/evidence` | `getFullText()` → `GET /runs/{r}/reading/candidates/{c}/full-text` khi người dùng mở bài. `listEvidence()` → `GET /runs/{r}/evidence`. `listAssessments()` → `GET /runs/{r}/gap-check/assessments`. | Hiển thị trích đoạn, locator, trạng thái xác minh, coverage, bằng chứng thiếu, mâu thuẫn và `next_action` theo assessment. Khi `proceed`, cho người dùng xem snapshot A2. Khi `create_draft`, hiển thị giới hạn của nhánh draft. |
| Báo cáo, `/runs/:runId/report` | `listFindings()` → `GET /runs/{r}/synthesis/findings`. `getReport()` → `GET /runs/{r}/report`, có thể truyền `?version=N`. | Hiển thị `draft` hoặc `reviewed`, phiên bản, nội dung, references và limitations. Dùng ID bằng chứng để liên kết finding với trích đoạn đã lưu. |

Luồng thao tác theo module dùng các router đã có. [Router tổng](../../backend/app/api/v1/router.py) và các `schemas.py` là nguồn để chốt path và kiểu dữ liệu. Khi dựng client, lấy snapshot OpenAPI từ backend local để đối chiếu kiểu request/response.

### Điểm tích hợp workflow

[graph.py](../../backend/app/workflow/graph.py) có `run_workflow(run_id, actor_id, steps)`. Router tổng hiện chưa công khai API chạy hoặc resume graph, stream tiến độ hay danh sách run. Vì vậy có thể xây và nghiệm thu màn hình qua API từng bước và đọc artifact đã lưu từ lượt chạy backend.

Nếu yêu cầu phát hành bao gồm nút chạy và tiếp tục tự động trong trình duyệt, bổ sung một mốc backend riêng. Đề xuất chốt hợp đồng cho thao tác chạy/tiếp tục theo `run_id` và đọc trạng thái xử lý, rồi gọi lại `run_workflow()` từ một use case backend. Xác định cách ghi và đọc các kết quả chờ A1/A2, lỗi và hoàn tất sau refresh. Trước khi nối UI, kiểm tra phiên chạy trùng trên cùng run, resume với snapshot mới nhất và cách biết kết quả sau mất kết nối. Browser chỉ gửi thao tác và đọc trạng thái. Graph giữ quyền chọn bước tiếp theo. Nhánh quay lại Search hoặc A1 chỉ hiển thị hành động tự động khi backend đã hỗ trợ chuyển tiếp tương ứng.

## 4. Cấu trúc file dự kiến

| Đường dẫn | Trách nhiệm |
| --- | --- |
| `frontend/src/routes.tsx` | Khai báo route và layout chung cho một run. |
| `frontend/src/api/client.ts`, `types.ts` | Gửi JSON, đọc lỗi FastAPI và khai báo kiểu theo OpenAPI. |
| `frontend/src/features/runs/RunHome.tsx` | Tạo run, mở theo UUID, điều hướng đến run. |
| `frontend/src/features/planning/PlanPanel.tsx` | Tạo plan và hiển thị phiên bản. |
| `frontend/src/features/approval/ApprovalPanel.tsx` | Hiển thị snapshot và gửi quyết định cho A1 hoặc A2. |
| `frontend/src/features/sources/SourcesPage.tsx` | Hiển thị attempts, ứng viên và quyết định Screening. |
| `frontend/src/features/evidence/EvidencePage.tsx` | Đọc trích đoạn, locator và assessment. |
| `frontend/src/features/reports/ReportPage.tsx` | Đọc findings và báo cáo theo phiên bản. |

Đặt hàm API có kiểu cạnh từng feature khi thực hiện. Giao diện desktop dùng một thanh điều hướng theo chặng và vùng nội dung cho tác vụ đang xem. Ở màn hình hẹp, xếp điều hướng và nội dung theo chiều dọc. Giữ nhãn trạng thái bằng chữ và cho phép thao tác bằng bàn phím. Reviewer xem đúng snapshot trước khi gửi quyết định.

## 5. Thứ tự triển khai và nghiệm thu

| Mốc | Công việc | Tiêu chí nghiệm thu |
| --- | --- | --- |
| FE-01 | Khởi tạo frontend, proxy, client, trang tạo/mở run. | Tạo câu hỏi hợp lệ từ trình duyệt. Ghi lại `run_id`, reload URL và đọc đúng run qua GET. Câu hỏi trống hiển thị lỗi trường. |
| FE-02 | Plan và A1. | Tạo plan bằng provider đã cấu hình, đọc lại plan/version, hiển thị snapshot và duyệt. Kiểm tra từ chối hoặc yêu cầu sửa, thiếu lý do và snapshot cũ bị backend chặn. |
| FE-03 | Search và Screening. | Run đã duyệt A1 nhận attempts và candidates. Run chưa duyệt bị chặn. Mở một candidate, đọc tiêu chí, ghi một quyết định hợp lệ và kiểm lại từ API. Hiển thị lỗi nguồn và kết quả một phần. |
| FE-04 | Reading, Gap Check và A2. | Mở run có artifact đã lưu, lần từ assessment đến evidence và candidate. Kiểm tra nhánh `proceed`, nhánh `create_draft` và việc tải lại khi A2 trả xung đột. |
| FE-05 | Findings và Report. | Mở cả draft và reviewed từ backend, kiểm tra phiên bản, references, limitations và link evidence. Kiểm tra tình huống run có thật nhưng chưa có report. |
| FE-06 | Điều khiển workflow từ trình duyệt nếu nằm trong phạm vi phát hành. | Qua endpoint đã chốt, chạy một run, dừng ở A1/A2, tải lại trang, duyệt rồi tiếp tục cùng `run_id`. Đối chiếu các ID snapshot, assessment và report. Kiểm tra chạy trùng và lỗi provider. |

## 6. Kiểm thử và xử lý lỗi

- Dùng PostgreSQL đã migrate theo [AGENTS.md](../../AGENTS.md). Nghiệm thu FE-01 đến FE-05 qua trình duyệt với FastAPI thật và xác nhận readback. Ghi lại run, phiên bản plan, approval/snapshot, candidate, assessment và report tương ứng với từng mốc đã chạy. Với kịch bản gọi nguồn hoặc LLM, ghi lỗi quan sát được và đánh dấu mốc chưa đạt nếu provider chặn luồng.
- Dùng kiểm thử component cho biểu mẫu, lỗi và điều kiện hiển thị nút duyệt. Dùng browser test cho luồng tạo run, refresh và A1. Ở FE-06, kiểm thử backend về bàn giao giữa các bước, approval và resume trước khi chạy browser test toàn luồng.
- `401` hiển thị lỗi cấu hình danh tính local. `404` hiển thị thông báo theo tài nguyên đang mở. `409` tải lại run và artifact liên quan rồi yêu cầu người dùng xem nội dung hiện hành trước khi thao tác lại. `422` gắn lỗi vào trường tương ứng. `502/503/504` hiển thị mã provider khi API cung cấp.
- Khóa nút trong lúc gửi thao tác ghi. Nếu mất kết nối sau khi gửi, đọc lại tài nguyên trước khi cho gửi lại. `200` và `201` đều được xử lý theo hợp đồng của endpoint, như tạo plan mới và trả lại plan đã tồn tại.
