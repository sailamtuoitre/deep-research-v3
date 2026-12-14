# Deep Research V3 frontend

Khởi động PostgreSQL, cấu hình `backend/.env` và chạy migration theo [AGENTS.md](../AGENTS.md). Đặt `LOCAL_OWNER_ID` là UUID cố định của người dùng local trước khi chạy FastAPI.

Trong `frontend/`:

```powershell
npm.cmd ci
npm.cmd run dev
```

Mở `http://127.0.0.1:5173`. Vite chuyển tiếp `/api/v1` đến FastAPI tại `http://127.0.0.1:8000`. Nếu API chạy ở cổng khác, có thể đặt `BACKEND_URL` trong `frontend/.env.local`.

`npm.cmd run build` kiểm tra TypeScript và tạo bản build tại `dist/`.
