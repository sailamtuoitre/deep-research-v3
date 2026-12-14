export class ApiError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message);
  }
}

export async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`/api/v1${path}`, options);
  if (response.ok) {
    return response.json() as Promise<T>;
  }

  const body = await response.json().catch(() => null);
  const detail = body?.detail;
  const validationMessage = Array.isArray(detail) ? detail[0]?.msg : undefined;
  const message = typeof detail === "string" ? detail : validationMessage;
  throw new ApiError(response.status, message || `Yêu cầu thất bại (HTTP ${response.status}).`);
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "Kiểm tra LOCAL_OWNER_ID trong cấu hình backend.";
    if (error.status >= 500) return "Backend chưa sẵn sàng. Kiểm tra FastAPI và PostgreSQL.";
    return error.message;
  }
  return "Không kết nối được với backend. Hãy thử lại.";
}
