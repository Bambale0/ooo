import assert from "node:assert/strict";
import test from "node:test";

import { APIError, Client, ProtocolError, SubmissionUnknown, TransportError } from "../dist/index.js";

const origin = "https://api.example.test";
const apiKey = "fixture-key";
const mock = (respond) => new Client({ baseUrl: origin, apiKey, fetch: respond });

test("catalog, video submit, status and same-origin download preserve public paths", async () => {
  const calls = [];
  const client = mock(async (input, init) => {
    const url = new URL(input);
    calls.push(url.pathname);
    assert.equal(url.origin, origin);
    assert.equal(new Headers(init.headers).get("Authorization"), "Bearer fixture-key");
    assert.equal(init.redirect, "manual");
    if (init.method === "POST") {
      assert.equal(new Headers(init.headers).get("Idempotency-Key"), "persisted-1");
      assert.deepEqual(JSON.parse(init.body), { model: "fixture-model", prompt: "demo" });
      return Response.json({ request_id: "job-1", future: true }, { status: 202 });
    }
    if (url.pathname.endsWith("/content")) return new Response("video");
    if (url.pathname.endsWith("/job-1")) return Response.json({ request_id: "job-1", status: "done" });
    return Response.json({ object: "list", data: [{ id: "fixture-model" }] });
  });
  assert.equal((await client.listModels()).data[0].id, "fixture-model");
  const submission = await client.createVideo({ model: "fixture-model", prompt: "demo" }, "persisted-1");
  assert.equal(submission.future, true);
  assert.equal((await client.getVideo(submission.request_id)).status, "done");
  assert.equal(Buffer.from(await client.downloadVideo(submission.request_id)).toString(), "video");
  assert.deepEqual(calls, ["/v1/models", "/v1/videos/generations", "/v1/videos/job-1", "/v1/videos/job-1/content"]);
});

test("unknown billing outcome preserves caller key without retry or private exception text", async () => {
  let calls = 0;
  const client = mock(async () => { calls++; throw Error("private diagnostic"); });
  await assert.rejects(client.createVideo({ model: "fixture-model" }, "stable-key"), (error) =>
    error instanceof SubmissionUnknown && error.idempotencyKey === "stable-key" && !String(error).includes("private"),
  );
  assert.equal(calls, 1);
});

test("body read failure is also unknown for a submit", async () => {
  const body = new ReadableStream({ start(controller) { controller.error(Error("private diagnostic")); } });
  const client = mock(async () => new Response(body, { status: 202 }));
  await assert.rejects(client.createVideo({ model: "fixture-model" }, "stable-key"), SubmissionUnknown);
});

test("HTTP errors expose safe metadata and never follow redirects", async () => {
  let calls = 0;
  const client = mock(async () => {
    calls++;
    return Response.json({ error: { type: "insufficient_balance", message: "private diagnostic" } }, {
      status: 402, headers: { "Retry-After": "30", "X-Request-Id": "trace-1" },
    });
  });
  await assert.rejects(client.createVideo({ model: "fixture-model" }, "stable-key"), (error) =>
    error instanceof APIError && error.status === 402 && error.code === "insufficient_balance" &&
    error.retryAfterSeconds === 30 && error.requestId === "trace-1" && !String(error).includes("private"),
  );
  const redirect = mock(async (_, init) => {
    assert.equal(init.redirect, "manual");
    return new Response(null, { status: 307, headers: { Location: "https://other.example.test" } });
  });
  await assert.rejects(redirect.listModels(), (error) => error instanceof APIError && error.status === 307);
  assert.equal(calls, 1);
});

test("invalid inputs and pre-cancelled call never reach transport", async () => {
  assert.throws(() => new Client({ baseUrl: "https://api.example.test/path", apiKey }), TypeError);
  const client = mock(() => assert.fail("unexpected fetch"));
  await assert.rejects(client.getVideo("../private"), TypeError);
  await assert.rejects(client.createVideo({ model: "fixture-model" }, "short"), TypeError);
  const controller = new AbortController();
  controller.abort();
  await assert.rejects(client.createVideo({ model: "fixture-model" }, "stable-key", { signal: controller.signal }),
    TransportError);
});

test("successful status with the wrong job ID fails closed", async () => {
  const client = mock(async () => Response.json({ request_id: "wrong-job", status: "done" }));
  await assert.rejects(client.getVideo("job-1"), ProtocolError);
});

test("every text and image JSON method uses its own endpoint and caller key", async () => {
  for (const [method, path, field] of [
    ["chatCompletions", "chat/completions", "choices"],
    ["createResponse", "responses", "output"],
    ["createImage", "images/generations", "data"],
    ["editImage", "images/edits", "data"],
  ]) {
    let calls = 0;
    const client = new Client({
      baseUrl: "https://example.invalid", apiKey: "test-key",
      fetch: async (url, init) => {
        calls++;
        assert.equal(url, "https://example.invalid/v1/" + path);
        assert.equal(init.method, "POST");
        assert.equal(init.redirect, "manual");
        assert.equal(init.headers["Idempotency-Key"], "persisted-operation");
        assert.deepEqual(JSON.parse(init.body), { model: "fixture" });
        return Response.json({ [field]: [] });
      },
    });
    await assert.rejects(client[method]({ model: "fixture", stream: true }, "persisted-operation"), TypeError);
    assert.deepEqual(await client[method]({ model: "fixture" }, "persisted-operation"), { [field]: [] });
    assert.equal(calls, 1);
  }
});
