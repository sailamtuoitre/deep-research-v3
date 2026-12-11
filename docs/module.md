# Kế hoạch triển khai module nghiệp vụ

Mỗi module là một package `backend/app/module_<tên>/`. Ví dụ đầu tiên là `module_runs/`, phụ trách vòng đời của một lượt nghiên cứu. Tài liệu này mô tả cấu trúc đích và trình tự triển khai. Xem vị trí các package trong [bản đồ codebase](codebase.md) và dữ liệu thuộc từng module trong [kiến trúc](architecture%20%281%29.md).

## 1. Xác định trách nhiệm trước khi tạo file


| Nội dung            | Câu hỏi cần trả lời                                         | Ví dụ với Runs                                                                                                           |
| ------------------- | ----------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| Use case và bên gọi | Ai gọi module để làm gì?                                    | API gọi `create_run` và `get_run`. Workflow gọi các use case chuyển trạng thái khi được triển khai.                      |
| Đầu vào và đầu ra   | Cần dữ liệu gì và trả về gì?                                | `create_run` nhận danh tính người gọi và câu hỏi. Kết quả gồm ID, trạng thái, version và thời điểm tạo.                  |
| Quy tắc và lỗi      | Kiểm tra gì trước khi ghi?                                  | Câu hỏi có nội dung sau khi trim, người tạo là chủ sở hữu, run mới có `status=created`, `stage=NULL`, `state_version=1`. |
| Dữ liệu sở hữu      | Module chịu trách nhiệm với bảng nào?                       | Runs sở hữu `research_runs` và `run_events`.                                                                             |
| Phụ thuộc           | Cần DB, dịch vụ ngoài hay hợp đồng của module khác khi nào? | Tạo run cần danh tính từ lớp gọi và một giao dịch PostgreSQL để lưu run cùng event.                                      |


## 2. Các phần của một module

Hợp đồng đầu vào, đầu ra và quy tắc nghiệp vụ là phần cốt lõi. Thêm file khi use case thực sự cần trách nhiệm tương ứng.


| File              | Khi nào cần                                                                             | Phụ thuộc trực tiếp                                                |     |
| ----------------- | --------------------------------------------------------------------------------------- | ------------------------------------------------------------------ | --- |
| `__init__.py`     | Khai báo package. Có thể để trống.                                                      | Thư viện chuẩn khi cần.                                            |     |
| `domain.py`       | Khai báo trạng thái, entity và quy tắc nghiệp vụ.                                       | Thư viện chuẩn và kiểu nghiệp vụ thuần Python.                     |     |
| `service.py`      | Cung cấp use case mà API hoặc workflow có thể gọi.                                      | Domain, kiểu đầu vào/đầu ra và port do bên gọi lắp vào.            |     |
| `ports.py`        | Khai báo giao diện khi use case cần lưu dữ liệu, mở transaction hoặc gọi dịch vụ ngoài. | `Protocol` và kiểu nghiệp vụ dùng trong giao diện.                 |     |
| `models.py`       | Ánh xạ bảng mà module sở hữu.                                                           | SQLAlchemy và `app.db.base.Base`.                                  |     |
| `repository.py`   | Đọc và ghi bảng, chuyển đổi giữa ORM và dữ liệu nghiệp vụ.                              | SQLAlchemy session, ORM model và domain của module.                |     |
| `schemas.py`      | Khai báo request và response khi có HTTP API.                                           | Pydantic và kiểu công khai cần cho hợp đồng HTTP.                  |     |
| `router.py`       | Khai báo endpoint, lấy caller, gọi use case và ánh xạ lỗi sang HTTP.                    | FastAPI, HTTP DTO, public service và dependency của module.        |     |
| `dependencies.py` | Lắp service với repository, session hoặc adapter thật.                                  | Config, DB session và các lớp triển khai cần lắp.                  |     |
| `adapters/`       | Hiện thực tích hợp provider, LLM hoặc nguồn ngoài khi use case cần.                     | Port tương ứng, client HTTP hoặc SDK và cấu hình tại lớp tích hợp. |     |
| `exceptions.py`   | Tách lỗi nghiệp vụ dùng chung trong module khi cần.                                     | Kiểu lỗi thuần Python.                                             |     |


Migration đặt tại `backend/app/alembic/versions/`. `env.py` của Alembic nạp ORM model vào metadata chung. Unit test và integration test đặt trong `backend/tests/unit/` và `backend/tests/integration/`. Xem [thiết kế schema](schemas.md).

## 3. Chiều phụ thuộc

```mermaid
flowchart LR
    API["Router hoặc workflow node"] --> Service["Service"]
    Service --> Domain["Domain"]
    Service --> Port["Repository hoặc provider port"]
    Repository["SQLAlchemy repository"] -. "hiện thực" .-> Port
    Provider["Provider adapter"] -. "hiện thực" .-> Port
    Repository["SQLAlchemy repository"] --> Model["ORM model và DB session"]
```

- Domain giữ quy tắc nghiệp vụ thuần Python. Service nhận dependency qua giao diện và có thể chạy unit test với một bản giả lập trong bộ nhớ.
- Lớp tích hợp biết FastAPI, SQLAlchemy, LangGraph hoặc SDK tương ứng. `dependencies.py` lắp các implementation vào service tại điểm vào.
- Khi cần dữ liệu của module khác, gọi use case công khai hoặc truyền ID và DTO đã được xác định. ORM và repository thuộc nội bộ module sở hữu dữ liệu. Workflow điều phối thứ tự gọi để tránh phụ thuộc vòng tròn.
- Service hoặc unit of work xác định thời điểm commit. Repository đọc và ghi qua session được cấp. Kết thúc transaction trước khi gọi provider và kiểm tra lại trạng thái/version trong transaction ghi kết quả nếu use case có I/O bên ngoài.

## 4. Quy trình khai báo và kiểm thử dữ liệu cho từng module

Khi bắt đầu một module, chọn use case đầu tiên và triển khai trọn luồng dữ liệu của use case đó. Hoàn thành các bước áp dụng dưới đây trước khi chuyển sang module tiếp theo.


| Bước                   | Việc thực hiện                                                                                                                                                                                                                                                              | Kết quả cần xác nhận                                                                                 |
| ---------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------- |
| 1. Khai báo schema     | Xác định tên trường, kiểu, trường bắt buộc hoặc có thể null, giá trị mặc định và ràng buộc. Chuẩn bị một mẫu dữ liệu hợp lệ và một mẫu sai kiểu hoặc sai ràng buộc. Khai báo DTO đầu vào/đầu ra trong `schemas.py` nếu có HTTP, hoặc kiểu dữ liệu công khai nếu gọi nội bộ. | Hợp đồng ghi rõ dữ liệu module nhận, lưu và trả.                                                     |
| 2. Tạo schema lưu trữ  | Nếu module có bảng riêng, khai báo ORM trong `models.py`, tạo revision Alembic cho bảng và ràng buộc cần ở bước này, rồi chạy `uv run alembic upgrade head` từ `backend/` trên PostgreSQL kiểm thử.                                                                         | Migration chạy thành công, revision hiện hành và các bảng, cột, kiểu dữ liệu cần dùng khớp thiết kế. |
| 3. Kiểm thử ghi và đọc | Gọi use case hoặc repository với dữ liệu mẫu, commit theo ranh giới transaction đã định, rồi đọc lại bằng session mới theo ID. Kiểm tra kiểu, giá trị, mặc định và quan hệ. Thử dữ liệu sai để xác nhận validation hoặc ràng buộc từ chối và không để lại bản ghi ghi dở.   | Dữ liệu hợp lệ được lưu và đọc lại đúng. Dữ liệu lỗi được từ chối ở lớp chịu trách nhiệm.            |
| 4. Kiểm thử điểm vào   | Nếu có API, gửi request tới endpoint rồi kiểm tra mã HTTP và JSON thô. Nếu module chỉ được gọi nội bộ, gọi public service hoặc workflow node và kiểm tra kiểu cùng giá trị đầu ra theo hợp đồng.                                                                            | Điểm vào thực tế trả đúng dữ liệu và lỗi cho bên gọi.                                                |


Ví dụ với `module_runs`, khai báo `CreateRunRequest`, `RunResponse` và mapping cho `research_runs` cùng `run_events`. Sau khi chạy migration, gửi câu hỏi mẫu qua endpoint tạo run. Dùng ID trả về để đọc lại bằng session mới, xác nhận `status="created"`, `state_version=1` và event tương ứng. Sau đó gửi câu hỏi chỉ có khoảng trắng, kiểm tra HTTP `422` và xác nhận không có run hay event mới từ request đó.

## 5. Trình tự triển khai mẫu cho `module_runs`

1. **Domain và use case.** Chốt đầu vào `caller_id` và `question` cho `create_run`. Viết quy tắc trim, khởi tạo trạng thái/version và kiểm tra quyền trong `domain.py` và `service.py`. Dùng port lưu dữ liệu để kiểm thử use case trong bộ nhớ.
2. **Lưu trữ.** Khai báo model cho `research_runs` và `run_events` trong `models.py`. Viết migration tạo bảng, FK và ràng buộc trong thư mục Alembic. Kiểm tra revision đã được dùng ở môi trường khác trước khi sửa revision hiện có. Triển khai `repository.py` và lắp qua `dependencies.py`. Ghi run và event trong cùng một transaction, rollback cả hai nếu một thao tác thất bại.
3. **HTTP.** Đặt `CreateRunRequest` và `RunResponse` trong `schemas.py`, khai báo `POST /api/v1/runs` trong `router.py` và đăng ký lên router tổng. Lấy `caller_id` từ dependency xác thực. Xác nhận hợp đồng danh tính trước khi chốt kiểu cột `owner_id`.
4. **Kiểm thử lưu trữ.** Chạy migration trên PostgreSQL kiểm thử. Kiểm tra lưu được run và event, rồi ép thao tác ghi event lỗi để xác nhận transaction rollback cả hai bản ghi. Sau khi thêm use case chuyển trạng thái, kiểm tra version cũ bị từ chối trước khi ghi.
5. **Kiểm thử API.** Dùng FastAPI `TestClient` gọi endpoint đã đăng ký và kiểm tra JSON thực tế theo `RunResponse`. Xem mục 6 để biết các kiểu dữ liệu và trường hợp cần kiểm tra.

Nếu đang học cách nối ORM với Alembic, có thể tạo và đọc thử riêng bảng `research_runs` trước. Mốc hoàn thành use case tạo run bao gồm lưu cả run và event trong cùng transaction.

## 6. Kiểm thử kiểu dữ liệu trả về từ API

Đặt bài kiểm thử dự kiến tại `backend/tests/integration/test_runs_api.py`. Dùng app thật đã đăng ký router, danh tính kiểm thử và PostgreSQL kiểm thử đã chạy migration. Khai báo `response_model=RunResponse` trên endpoint và kiểm tra dữ liệu lấy từ `response.json()`. Kiểm tra JSON trước khi parse bằng Pydantic để phát hiện kiểu sai mà Pydantic có thể tự ép, chẳng hạn chuỗi `"1"` thay cho số nguyên.


| Yêu cầu kiểm thử                                                    | Kết quả cần xác nhận                                                                                                                                                                    |
| ------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `POST /api/v1/runs` với `{"question": " Câu hỏi nghiên cứu mẫu? "}` | Mã thành công theo hợp đồng endpoint, đề xuất HTTP `201 Created`. Content type là `application/json`.                                                                                   |
| Kiểm tra các trường JSON                                            | `id` là chuỗi parse được thành UUID. `question` là chuỗi đã trim. `status` là chuỗi `"created"`. `stage` là `null` nếu được serialize hoặc được bỏ qua nếu DTO cấu hình bỏ trường null. |
| Kiểm tra version và thời điểm                                       | `state_version` là số nguyên JSON có giá trị `1`. `created_at` và `updated_at` là chuỗi ISO 8601 có thông tin múi giờ.                                                                  |
| Kiểm tra phạm vi dữ liệu                                            | Response chỉ chứa các trường công khai của `RunResponse`. `owner_id` và metadata nội bộ nằm ngoài hợp đồng response.                                                                    |
| `GET /api/v1/runs/{id}` bằng ID vừa tạo, khi endpoint đã triển khai | HTTP `200`. ID khớp kết quả POST và JSON tuân theo cùng hợp đồng `RunResponse`.                                                                                                         |
| POST thiếu `question`, sai kiểu hoặc chỉ có khoảng trắng            | HTTP `422`. Body lỗi có thông tin lỗi cho trường `question` theo hợp đồng validation.                                                                                                   |
| GET bằng danh tính khác, khi endpoint đã triển khai                 | HTTP `404` theo hợp đồng đọc tài nguyên, với body lỗi đúng định dạng công khai.                                                                                                         |


Ví dụ kiểm tra trực tiếp JSON sau lời gọi POST, với giả định endpoint đã chốt HTTP `201`.

```python
from datetime import datetime
from uuid import UUID

response = client.post(
    "/api/v1/runs", json={"question": "  Câu hỏi nghiên cứu mẫu?  "}
)

assert response.status_code == 201
assert response.headers["content-type"].split(";")[0] == "application/json"
body = response.json()
required = {"id", "question", "status", "state_version", "created_at", "updated_at"}
assert required <= body.keys() <= (required | {"stage"})
assert isinstance(body["id"], str)
UUID(body["id"])
assert body["question"] == "Câu hỏi nghiên cứu mẫu?"
assert body["status"] == "created"
assert body.get("stage") is None
assert type(body["state_version"]) is int
assert body["state_version"] == 1
for field in ("created_at", "updated_at"):
    assert isinstance(body[field], str)
    assert datetime.fromisoformat(body[field]).utcoffset() is not None
```

## 7. Tiêu chí hoàn thành một module

- [ ] Có use case công khai với đầu vào, đầu ra, quy tắc quyền và lỗi có thể kiểm thử.
- [ ] Schema của use case hiện tại đã được khai báo và có ca kiểm thử dữ liệu hợp lệ cùng dữ liệu bị từ chối trước khi triển khai module tiếp theo.
- [ ] Unit test chạy được domain và service bằng dependency giả cho những tích hợp đã khai báo.
- [ ] Module có dữ liệu lưu trữ đã chạy migration và kiểm thử repository, ràng buộc và rollback trên PostgreSQL kiểm thử.
- [ ] Module có HTTP hoặc workflow đã được lắp vào điểm vào thực tế và kiểm thử đầu vào, kết quả và lỗi ở lớp biên.
- [ ] Module có HTTP đã kiểm thử mã trạng thái, trường bắt buộc và tùy chọn, kiểu JSON và định dạng response thông qua yêu cầu gửi tới endpoint.
- [ ] Các lời gọi liên module đi qua hợp đồng công khai và không tạo vòng phụ thuộc.