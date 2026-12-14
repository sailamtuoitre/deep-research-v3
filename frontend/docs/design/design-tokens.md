# Design tokens: Deep Research V3

Nguồn: 6 màn mockup trong `docs/design/` (chi tiết run, duyệt A1, sàng lọc, Reading, Gap Check, báo cáo). Đặt file này tại `docs/design/design-tokens.md`. Frontend chuyển các giá trị dưới đây thành biến CSS trong `frontend/src/styles/tokens.css`; không để mã màu rải trong component.

## 1. Màu

| Token | Giá trị | Dùng cho |
| --- | --- | --- |
| `--bg` | `#F7F7F4` | Nền trang |
| `--surface` | `#FFFFFF` | Thẻ, header, bảng, ô nhập |
| `--surface-muted` | `#FAFAF8` | Hàng tiêu đề bảng |
| `--border` | `#E3E3DD` | Viền thẻ, bảng, header |
| `--border-subtle` | `#EFEFEA` | Đường kẻ giữa các hàng |
| `--border-control` | `#CFCFC8` | Viền nút, ô nhập, select |
| `--text` | `#1B1F23` | Chữ chính |
| `--text-muted` | `#4A5057` | Nhãn, chú thích, chữ phụ |
| `--accent` | `#0F766E` | Nút chính, nhấn, đường viền "đủ điều kiện" |
| `--accent-on` | `#FFFFFF` | Chữ trên nền `--accent` |
| `--ok-bg` / `--ok-fg` | `#D9F2EC` / `#0B5C54` | Thành công, include, xác minh xong |
| `--wait-bg` / `--wait-fg` | `#FDEBC8` / `#7A3E0A` | Chờ bạn, uncertain, thiếu, chưa xác minh |
| `--wait-line` | `#B45309` | Viền và vòng "bước hiện tại", thẻ cần hành động |
| `--neutral-bg` / `--neutral-fg` | `#ECECE7` / `#4A5057` | Trung tính, exclude, bước chưa tới |
| `--danger-fg` | `#9B1C1C` | Chữ nút "Từ chối" |
| `--highlight-bg` | `#D9F2EC` | Làm nổi đoạn trích trong toàn văn |

Quy tắc dùng màu:
- Vàng (`wait`) chỉ dành cho trạng thái cần người xem hoặc còn thiếu. Không dùng vàng để trang trí.
- Không dùng chỉ màu để phân biệt trạng thái: chip luôn có chữ.
- Các cặp chữ và nền ở bảng trên được chọn để đạt tối thiểu 4.5:1. Nếu đổi màu, kiểm lại bằng công cụ đo tương phản.

## 2. Kiểu chữ

Phông: **Inter** (400, 600, 700), dự phòng `system-ui, sans-serif`.

| Token | Cỡ / độ dày | Dùng cho |
| --- | --- | --- |
| `--fs-title` | 28px / 700, line-height 1.3 | Tiêu đề trang (báo cáo dùng 30px) |
| `--fs-stat` | 26px / 700 | Số liệu lớn trong thẻ tóm tắt |
| `--fs-h2` | 16-18px / 600 | Tiêu đề thẻ, mục |
| `--fs-body` | 14px / 400 | Nội dung chung, ô bảng, nút |
| `--fs-body-long` | 15px / 400, line-height 1.75 | Đoạn văn báo cáo |
| `--fs-small` | 13px / 400-600 | Nhãn, chú thích, tiêu đề cột |
| `--fs-chip` | 12px / 600 | Chip trạng thái, mã ID (`sq1`, `c1`) |

## 3. Khoảng cách, bo góc, kích thước

| Token | Giá trị | Ghi chú |
| --- | --- | --- |
| `--space-1..5` | 8, 12, 16, 20, 24px | Khoảng cách giữa các khối: 16 (thẻ trong cột), 20-24 (khối lớn) |
| `--header-h` | 60px | Thanh trên cùng, padding ngang 40px |
| `--page-max` | 1200px | Chiều rộng nội dung; báo cáo dùng 860px |
| `--page-pad` | 32px dọc, 40px ngang | Vùng nội dung |
| `--card-pad` | 20px | Padding thẻ |
| `--radius-card` | 12px | Thẻ, bảng |
| `--radius-control` | 8px | Nút, ô nhập, select |
| `--radius-chip` | 999px | Chip |
| `--touch-min` | 44px | Chiều cao tối thiểu của nút, ô nhập, select |

## 4. Thành phần

| Thành phần | Quy cách |
| --- | --- |
| **Thẻ** | Nền `--surface`, viền 1px `--border`, bo 12px, padding 20px. Thẻ cần hành động đổi viền sang `--wait-line`; thẻ "đủ điều kiện" đổi sang `--accent`. |
| **Nút** | Cao tối thiểu 44px, padding 11px 18px, bo 8px, chữ 14px/600. Mặc định: nền trắng, viền `--border-control`. Chính (`primary`): nền và viền `--accent`, chữ trắng. Đang chọn (bộ lọc): nền và viền `--text`, chữ trắng. Nguy hiểm: chữ `--danger-fg`. Dùng `<button>` thật. |
| **Chip** | Padding 2px 10px, bo tròn, chữ 12px/600. Ba biến thể: `ok`, `wait`, `no` (trung tính). |
| **Bảng** | `<table>` thật. Nền trắng, viền ngoài `--border`, bo 12px (`border-collapse: separate; border-spacing: 0; overflow: clip`). Tiêu đề: nền `--surface-muted`, chữ 13px/600 `--text-muted`. Ô: padding 12-16px, đường kẻ dưới `--border-subtle`, hàng cuối không kẻ. Bọc trong khung `overflow-x: auto` ở màn hẹp. |
| **Thanh tiến độ 9 bước** | Chấm tròn 30px, số bên trong. Xong: nền `--accent`, chữ trắng. Hiện tại: nền trắng, viền 2px `--wait-line`, nhãn đậm. Chưa tới: nền `--border`, chữ `--text-muted`. Cuộn ngang khi hẹp. |
| **Thanh độ phủ** | Cao 8px, bo 4px, nền `--neutral-bg`; phần đầy `--accent` (đủ) hoặc `--wait-line` (thiếu). Luôn kèm chip chữ. |
| **Thẻ số liệu** | Nhãn 13px `--text-muted`, số 26px/700, dòng chú thích 13px. Lưới `repeat(auto-fit, minmax(200px, 1fr))`. |
| **Mã tham chiếu** (`E3`) | Liên kết nền `--neutral-bg`, chữ `--ok-fg`, 12px/600, bo 4px; hover nền `--ok-bg`. |
| **Ô nhập, select** | Cao tối thiểu 44px, viền `--border-control`, bo 8px, luôn có `<label>` đi kèm. |

## 5. Ánh xạ trạng thái sang chip

Nhãn tiếng Việt đặt trong MỘT file `frontend/src/labels.ts`. Bảng này chỉ nêu biến thể màu. Liệt kê giá trị enum từ code thật, giá trị lạ hiện nguyên văn với biến thể `no`.

| Ngữ cảnh | Giá trị | Chip |
| --- | --- | --- |
| Run | `waiting_approval` | `wait` |
| Run | `completed` | `ok` |
| Run | `running`, `created`, `cancelled`, `failed`, `partial` | `no` (có thể dùng `wait` cho `failed`, `partial` nếu cần nổi bật) |
| Approval | `pending` | `wait` |
| Approval | `approved` | `ok` |
| Approval | `revision_requested`, `rejected`, `superseded` | `no` |
| Quyết định sàng lọc | `include` | `ok` |
| Quyết định sàng lọc | `exclude` | `no` |
| Quyết định sàng lọc | `uncertain` | `wait` |
| Xác minh evidence | `source_verified` | `ok` |
| Xác minh evidence | trạng thái khác | `wait` |
| Gap Check | `proceed` | `ok` |
| Gap Check | `create_draft`, `return_to_search`, `return_to_a1` | `wait` |
| Báo cáo | `reviewed` | `ok` |
| Báo cáo | `draft` | `wait` |
| Nguồn quyết định | `manual` → "Bạn", `agent` → "Agent", `rule` → "Quy tắc" | chữ thường, không chip |

## 6. Bố cục

- Desktop: header 60px, nội dung căn giữa trong `--page-max`. Trang chi tiết: cột chính (flex 2) và cột phụ (flex 1), cuộn xuống khi hẹp.
- Màn hẹp: các cột xếp dọc (`flex-wrap`), thanh tiến độ và bảng cuộn ngang trong khung riêng, không để trang cuộn ngang.
- Tab và thao tác bằng bàn phím phải dùng được; vùng bấm tối thiểu 44px.

## 7. Khối CSS mẫu

```css
:root {
  --bg: #F7F7F4;
  --surface: #FFFFFF;
  --surface-muted: #FAFAF8;
  --border: #E3E3DD;
  --border-subtle: #EFEFEA;
  --border-control: #CFCFC8;

  --text: #1B1F23;
  --text-muted: #4A5057;

  --accent: #0F766E;
  --accent-on: #FFFFFF;

  --ok-bg: #D9F2EC;      --ok-fg: #0B5C54;
  --wait-bg: #FDEBC8;    --wait-fg: #7A3E0A;   --wait-line: #B45309;
  --neutral-bg: #ECECE7; --neutral-fg: #4A5057;
  --danger-fg: #9B1C1C;
  --highlight-bg: #D9F2EC;

  --radius-card: 12px;
  --radius-control: 8px;
  --radius-chip: 999px;
  --touch-min: 44px;

  --header-h: 60px;
  --page-max: 1200px;
  --card-pad: 20px;

  --font: Inter, system-ui, sans-serif;
}

body { margin: 0; font-family: var(--font); background: var(--bg); color: var(--text); }
```

## 8. Lưu ý

- Mọi chữ, con số, tên bài báo và DOI trong mockup là **dữ liệu mẫu**. Không chép vào code như dữ liệu thật.
- Mockup không dùng biểu tượng hay emoji; nếu thêm biểu tượng, dùng SVG đường nét và có `aria-label` cho nút chỉ có biểu tượng.
- File `.dc.html` trong `docs/design/` chỉ để tham khảo cấu trúc, không import hay chạy.
