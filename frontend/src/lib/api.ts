/** Requests to the server. Sign-in is an HttpOnly cookie, so there is no token to handle. */

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export const HEADERS = { 'X-Requested-With': 'visionforge' };

function describe(detail: unknown): string {
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    // Validation errors: say which field and what is wrong with it.
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) => `${String(d.loc?.at(-1) ?? '')}: ${d.msg}`)
      .join('. ');
  }
  return 'Something went wrong.';
}

export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { ...HEADERS };
  let payload: BodyInit | undefined;
  if (body instanceof FormData || body instanceof Blob) payload = body;
  else if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    payload = JSON.stringify(body);
  }
  let response: Response;
  try {
    response = await fetch(`/api${path}`, { method, headers, body: payload });
  } catch {
    throw new ApiError(0, 'Cannot reach the server. Check your connection.');
  }
  if (response.ok) {
    return (response.status === 204 ? undefined : await response.json()) as T;
  }
  const detail = await response
    .json()
    .then((b: { detail?: unknown }) => describe(b.detail))
    .catch(() => `The server answered with an error (${response.status}).`);
  if (response.status === 401 && !path.startsWith('/auth/')) {
    window.dispatchEvent(new Event('signed-out'));
  }
  throw new ApiError(response.status, detail);
}

export const get = <T>(path: string) => request<T>('GET', path);
export const post = <T>(path: string, body?: unknown) => request<T>('POST', path, body);
export const put = <T>(path: string, body: unknown) => request<T>('PUT', path, body);
export const patch = <T>(path: string, body: unknown) => request<T>('PATCH', path, body);
export const del = (path: string) => request<void>('DELETE', path);

export function upload<T>(
  path: string,
  file: File,
  onProgress?: (fraction: number) => void,
): Promise<T> {
  const form = new FormData();
  form.append('file', file);
  if (!onProgress) return post<T>(path, form);
  // fetch cannot report upload progress, which matters for large archives.
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `/api${path}`);
    for (const [name, value] of Object.entries(HEADERS)) xhr.setRequestHeader(name, value);
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onerror = () => reject(new ApiError(0, 'The upload was interrupted.'));
    xhr.onload = () => {
      let data: { detail?: unknown } = {};
      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        // Not JSON: fall through to the general message.
      }
      if (xhr.status < 300) resolve(data as T);
      else reject(new ApiError(xhr.status, describe(data.detail)));
    };
    xhr.send(form);
  });
}

export const fileUrl = (id: string) => `/api/images/${id}/file`;
export const frameUrl = (clip: string, frame: number) => `/api/clips/${clip}/frames/${frame}`;
export const thumbUrl = (id: string) => `/api/images/${id}/thumb`;
