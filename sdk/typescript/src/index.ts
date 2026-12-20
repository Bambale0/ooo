/** Server-side client for the published Neironych model catalog and video endpoints. */

const identifier = /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}(?![\s\S])/;
const idempotency = /^[!-~]{8,160}(?![\s\S])/;
const publicCode = /^[a-z][a-z0-9_]{0,79}(?![\s\S])/;
type JsonObject = Record<string, unknown>;
type Fetch = (url: string, init: RequestInit) => Promise<Response>;

export interface ClientOptions {
  baseUrl: string;
  apiKey: string;
  timeoutMs?: number;
  fetch?: Fetch;
}

export interface RequestOptions {
  signal?: AbortSignal;
}

export interface Model extends JsonObject {
  id: string;
}

export interface ModelList extends JsonObject {
  object: "list";
  data: Model[];
}

export interface GenerationInput extends JsonObject {
  model: string;
  stream?: false;
}

export type GenerationResult<Field extends string> = JsonObject & Record<Field, unknown[]>;

export interface VideoInput extends JsonObject {
  model: string;
}

export interface VideoSubmission extends JsonObject {
  request_id: string;
  client_request_id?: string;
}

export interface VideoStatus extends VideoSubmission {
  /** Common values are pending, done, failed and expired. Preserve future values. */
  status: string;
}

export class APIError extends Error {
  readonly status: number;
  readonly code?: string;
  readonly requestId?: string;
  readonly retryAfterSeconds?: number;

  constructor(status: number, code?: string, requestId?: string, retryAfterSeconds?: number) {
    super(`API request returned HTTP ${status}`);
    this.name = "APIError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

export class ProtocolError extends Error {}
export class TransportError extends Error {}

export class SubmissionUnknown extends TransportError {
  readonly idempotencyKey: string;

  constructor(idempotencyKey: string) {
    super("Submission outcome unknown; keep the original idempotency key and payload");
    this.name = "SubmissionUnknown";
    this.idempotencyKey = idempotencyKey;
  }
}

function object(value: unknown): value is JsonObject {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function safeId(value: unknown): value is string {
  return typeof value === "string" && identifier.test(value);
}

function videoPath(id: string, suffix = ""): string {
  if (!safeId(id)) throw new TypeError("invalid video request ID");
  return `/v1/videos/${id}${suffix}`;
}

async function makeError(response: Response): Promise<APIError> {
  const unknown: unknown = await response.json().catch(() => undefined);
  const candidate = object(unknown)
    ? object(unknown.error) ? unknown.error.code ?? unknown.error.type : unknown.detail
    : undefined;
  const code = typeof candidate === "string" && publicCode.test(candidate)
    ? candidate : undefined;
  const id = response.headers.get("X-Request-Id");
  const seconds = response.headers.get("Retry-After") ?? "";
  return new APIError(response.status, code, safeId(id) ? id : undefined,
    /^[0-9]{1,9}$/.test(seconds) ? Number(seconds) : undefined);
}

export class Client {
  readonly #baseUrl: string;
  readonly #apiKey: string;
  readonly #timeoutMs: number;
  readonly #fetch: Fetch;

  constructor({ baseUrl, apiKey, timeoutMs = 30_000, fetch: fetcher = globalThis.fetch }: ClientOptions) {
    const url = new URL(baseUrl);
    if (
      !/^https:\/\/[^/]+\/?$/.test(baseUrl) || url.protocol !== "https:" || url.pathname !== "/" || url.username || url.password ||
      /[^!-~]|[?#\\]/.test(baseUrl)
    ) throw new TypeError("baseUrl must be a bare HTTPS API origin");
    if (!apiKey || /[^!-~]/.test(apiKey)) throw new TypeError("invalid API key format");
    if (!Number.isInteger(timeoutMs) || timeoutMs <= 0 || timeoutMs > 2_147_483_647) {
      throw new TypeError("timeoutMs must be a positive integer no greater than 2147483647");
    }
    this.#baseUrl = url.origin;
    this.#apiKey = apiKey;
    this.#timeoutMs = timeoutMs;
    this.#fetch = fetcher;
  }

  async #request(
    path: string, options: RequestOptions, body?: string, key?: string, raw = false,
  ): Promise<unknown> {
    if (options.signal?.aborted) throw new TransportError("API request aborted before it was sent");
    const timeoutSignal = AbortSignal.timeout(this.#timeoutMs);
    const signal = options.signal ? AbortSignal.any([options.signal, timeoutSignal]) : timeoutSignal;
    let response: Response;
    try {
      response = await this.#fetch(this.#baseUrl + path, {
        method: key ? "POST" : "GET",
        headers: {
          Authorization: `Bearer ${this.#apiKey}`,
          ...(key ? { "Idempotency-Key": key, "Content-Type": "application/json" } : {}),
        },
        body,
        signal,
        redirect: "manual",
      });
    } catch {
      if (key) throw new SubmissionUnknown(key);
      throw new TransportError("API request did not complete");
    }
    if (!response.ok) throw await makeError(response);
    try {
      return raw ? await response.arrayBuffer() : await response.json();
    } catch {
      if (key) throw new SubmissionUnknown(key);
      if (signal.aborted) throw new TransportError("API response did not complete");
      throw new ProtocolError("Unexpected API response shape");
    }
  }

  async listModels(options: RequestOptions = {}): Promise<ModelList> {
    const value = await this.#request("/v1/models", options);
    if (!object(value) || value.object !== "list" || !Array.isArray(value.data)
      || !value.data.every((item) => object(item) && typeof item.id === "string")) {
      throw new ProtocolError("Unexpected model catalog response");
    }
    return value as ModelList;
  }

  async #generateJson<Field extends string>(
    path: string, field: Field, payload: GenerationInput, key: string, options: RequestOptions,
  ): Promise<GenerationResult<Field>> {
    if (typeof payload.model !== "string" || !payload.model) throw new TypeError("select a model explicitly");
    if (payload.stream !== undefined && payload.stream !== false) {
      throw new TypeError("this method accepts non-streaming JSON only");
    }
    if (!idempotency.test(key)) throw new TypeError("invalid idempotency key format");
    const value = await this.#request(path, options, JSON.stringify(payload), key);
    if (!object(value) || !Array.isArray(value[field])) throw new SubmissionUnknown(key);
    return value as GenerationResult<Field>;
  }

  async chatCompletions(payload: GenerationInput, key: string, options: RequestOptions = {}): Promise<GenerationResult<"choices">> {
    return this.#generateJson("/v1/chat/completions", "choices", payload, key, options);
  }

  async createResponse(payload: GenerationInput, key: string, options: RequestOptions = {}): Promise<GenerationResult<"output">> {
    return this.#generateJson("/v1/responses", "output", payload, key, options);
  }

  async createImage(payload: GenerationInput, key: string, options: RequestOptions = {}): Promise<GenerationResult<"data">> {
    return this.#generateJson("/v1/images/generations", "data", payload, key, options);
  }

  async editImage(payload: GenerationInput, key: string, options: RequestOptions = {}): Promise<GenerationResult<"data">> {
    return this.#generateJson("/v1/images/edits", "data", payload, key, options);
  }

  async createVideo(payload: VideoInput, key: string, options: RequestOptions = {}): Promise<VideoSubmission> {
    if (typeof payload.model !== "string" || !payload.model) throw new TypeError("select a model explicitly");
    if (!idempotency.test(key)) throw new TypeError("invalid idempotency key format");
    const value = await this.#request("/v1/videos/generations", options, JSON.stringify(payload), key);
    if (!object(value) || !safeId(value.request_id) ||
      (value.client_request_id !== undefined && typeof value.client_request_id !== "string")) {
      throw new SubmissionUnknown(key);
    }
    return value as VideoSubmission;
  }

  async getVideo(requestId: string, options: RequestOptions = {}): Promise<VideoStatus> {
    const value = await this.#request(videoPath(requestId), options);
    if (!object(value) || value.request_id !== requestId || typeof value.status !== "string" ||
      (value.client_request_id !== undefined && typeof value.client_request_id !== "string")) {
      throw new ProtocolError("Unexpected video status response");
    }
    return value as VideoStatus;
  }

  async downloadVideo(requestId: string, options: RequestOptions = {}): Promise<ArrayBuffer> {
    return await this.#request(videoPath(requestId, "/content"), options, undefined, undefined, true) as ArrayBuffer;
  }
}
