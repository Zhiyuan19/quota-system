export class ApiResponse<T> {
  code: number;
  message: string;
  data: T;

  static success<T>(data: T, message = 'success'): ApiResponse<T> {
    const response = new ApiResponse<T>();
    response.code = 0;
    response.message = message;
    response.data = data;
    return response;
  }

  static error(message: string, code = -1): ApiResponse<null> {
    const response = new ApiResponse<null>();
    response.code = code;
    response.message = message;
    response.data = null;
    return response;
  }
}

export class PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  pageSize: number;
  totalPages: number;
}
