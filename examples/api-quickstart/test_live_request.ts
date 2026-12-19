import assert from "node:assert/strict";
import { test } from "node:test";

import { send } from "./live_request.ts";

const env = { NEURONYCH_API_KEY: "test-key" };

test("paid POST cannot be sent without explicit opt-in", async () => {
  let calls = 0;
  await assert.rejects(send(["image"], env, async () => {
    calls++;
    throw new Error("not expected");
  }), /--allow-paid/);
  assert.equal(calls, 0);
});

test("video submission sends the saved key and original JSON bytes once", async () => {
  let calls = 0;
  const output = await send(
    ["video", "--allow-paid", "saved-key-123", "body.json"],
    env,
    async (url, init) => {
      calls++;
      assert.ok(String(url).endsWith("/v1/videos/generations"));
      assert.equal(init?.method, "POST");
      assert.equal(new Headers(init.headers).get("Idempotency-Key"), "saved-key-123");
      assert.equal(init.body, '{"model":"demo"}');
      assert.equal(init.redirect, "error");
      return Response.json({ request_id: "video-id-1234" }, { status: 202 });
    },
    () => '{"model":"demo"}',
  );
  assert.equal(calls, 1);
  assert.equal(output.body.request_id, "video-id-1234");
});

test("video polling uses same-origin GET with no body", async () => {
  await send(["status", "video-id-1234"], env, async (url, init) => {
    assert.ok(String(url).endsWith("/v1/videos/video-id-1234"));
    assert.equal(init?.method, "GET");
    assert.equal(init.body, undefined);
    return Response.json({ status: "done" });
  });
});
