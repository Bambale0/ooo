/** Neuronych API example for Node.js 24+. No dependency or retry loop. */
import { readFileSync } from "node:fs";

const origin = "https://api.xn--e1aikcel5c5a.online";
const id = /^[A-Za-z0-9._:-]{8,160}$/;
const routes = new Map([
  ["text", ["/v1/chat/completions", 200] as const],
  ["image", ["/v1/images/generations", 200] as const],
  ["edit", ["/v1/images/edits", 200] as const],
  ["video", ["/v1/videos/generations", 202] as const],
]);

export async function send(
  args: string[],
  env: Record<string, string | undefined>,
  transport: typeof fetch = fetch,
  read: (path: string) => string = (path) => readFileSync(path, "utf8"),
) {
  const [command, first, second, third] = args;
  const route = routes.get(command);
  const isStatus = command === "status";
  if (!route && !isStatus) throw new Error("Choose text, image, edit, video, or status.");
  if (!isStatus && first !== "--allow-paid") throw new Error("POST requires --allow-paid.");
  const base = new URL(env.NEURONYCH_API_BASE ?? origin);
  if (base.protocol !== "https:" || base.username || base.password ||
      base.pathname !== "/" || base.search || base.hash) {
    throw new Error("NEURONYCH_API_BASE must be an HTTPS origin without /v1.");
  }
  const key = env.NEURONYCH_API_KEY;
  if (!key || !/^[!-~]+$/.test(key)) throw new Error("Set NEURONYCH_API_KEY in the environment.");
  const headers: Record<string, string> = {
    Authorization: `Bearer ${key}`,
    Accept: "application/json",
  };
  let path: string, method: string, status: number, body: string | undefined;
  if (!route) {
    if (!first || !id.test(first) || args.length !== 2) throw new Error("Pass the original request_id.");
    path = "/v1/videos/" + first;
    method = "GET";
    status = 200;
  } else {
    if (!second || !id.test(second) || !third || args.length !== 4) {
      throw new Error("Pass the saved idempotency key and JSON file.");
    }
    body = read(third);
    const parsed: unknown = JSON.parse(body);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error("The request body file must contain one JSON object.");
    }
    [path, status] = route;
    method = "POST";
    headers["Content-Type"] = "application/json";
    headers["Idempotency-Key"] = second;
  }
  const response = await transport(new URL(path, base), {
    method, headers, body, redirect: "error", signal: AbortSignal.timeout(120_000),
  });
  const requestId = response.headers.get("X-Request-Id") ?? "";
  if (response.status !== status) {
    const reference = id.test(requestId) ? ` Request ID: ${requestId}.` : "";
    throw new Error(`HTTP ${response.status}.${reference} Inspect status before retrying.`);
  }
  return { requestId: id.test(requestId) ? requestId : null, body: await response.json() };
}

if (import.meta.main) {
  try {
    const result = await send(process.argv.slice(2), process.env);
    if (result.requestId) console.error("Request ID:", result.requestId);
    console.log(JSON.stringify(result.body));
  } catch (error) {
    const message = error instanceof Error ? error.message : "Request failed.";
    console.error(message, "Do not retry POST with a new key.");
    process.exitCode = 1;
  }
}
