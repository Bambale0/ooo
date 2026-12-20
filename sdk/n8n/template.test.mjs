import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

test("catalog workflow is manual, read-only and carries no credentials or live target", async () => {
  const workflow = JSON.parse(await readFile(new URL("./read-model-catalog.json", import.meta.url), "utf8"));
  assert.equal(workflow.active, false);
  assert.deepEqual(workflow.nodes.map(({ type }) => type), [
    "n8n-nodes-base.manualTrigger",
    "n8n-nodes-base.httpRequest",
  ]);
  assert.equal(new Set(workflow.nodes.map(({ id }) => id)).size, workflow.nodes.length);
  const [trigger, request] = workflow.nodes;
  assert.equal(workflow.connections[trigger.name].main[0][0].node, request.name);
  assert.equal(request.parameters.method, "GET");
  assert.equal(request.parameters.url, "https://api.example.invalid/v1/models");
  assert.equal(request.parameters.options.redirect.redirect.followRedirects, false);
  assert.equal(request.retryOnFail, false);
  for (const node of workflow.nodes) {
    assert.equal(node.credentials, undefined);
    assert.equal(node.parameters.sendHeaders, undefined);
    assert.equal(node.parameters.authentication, undefined);
    assert.equal(node.parameters.sendBody, undefined);
  }
  assert.equal(workflow.pinData, undefined);
});

test("generation exports are inactive, manual, credential-free and never retry", async () => {
  for (const [name, path] of [["chat", "chat/completions"], ["image", "images/generations"]]) {
    const raw = await readFile(new URL(`./generate-${name}.json`, import.meta.url), "utf8");
    const flow = JSON.parse(raw);
    assert.equal(flow.active, false);
    assert.equal(flow.nodes[0].type, "n8n-nodes-base.manualTrigger");
    const [trigger, request] = flow.nodes;
    assert.equal(flow.connections[trigger.name].main[0][0].node, request.name);
    assert.equal(request.credentials, undefined);
    assert.equal(request.parameters.genericAuthType, "httpHeaderAuth");
    assert.equal(request.parameters.method, "POST");
    assert.equal(request.parameters.url, "https://api.example.invalid/v1/" + path);
    assert.equal(request.parameters.options.redirect.redirect.followRedirects, false);
    assert.equal(request.retryOnFail, false);
    assert.deepEqual(request.parameters.headerParameters.parameters, [
      { name: "Idempotency-Key", value: "REPLACE_WITH_PERSISTED_OPERATION_KEY" },
    ]);
    assert.equal(JSON.parse(request.parameters.jsonBody).model, "REPLACE_WITH_MODEL_ID");
    assert.equal(flow.settings.saveManualExecutions, false);
  }
});

test("video templates submit a persisted key once, then only read an accepted ID", async () => {
  for (const [file, method, path] of [
    ["submit-video", "POST", "/v1/videos/generations"],
    ["check-video", "GET", "/v1/videos/REPLACE_WITH_REQUEST_ID"],
    ["download-video", "GET", "/v1/videos/REPLACE_WITH_REQUEST_ID/content"],
  ]) {
    const flow = JSON.parse(await readFile(new URL(`./${file}.json`, import.meta.url), "utf8"));
    const [trigger, request] = flow.nodes;
    assert.equal(flow.active, false);
    assert.equal(trigger.type, "n8n-nodes-base.manualTrigger");
    assert.equal(request.credentials, undefined);
    assert.equal(request.parameters.method, method);
    assert.equal(request.parameters.url, "https://api.example.invalid" + path);
    assert.equal(request.retryOnFail, false);
    assert.equal(request.parameters.options.redirect.redirect.followRedirects, false);
    if (method === "POST") {
      assert.equal(request.parameters.headerParameters.parameters[0].value, "REPLACE_WITH_PERSISTED_OPERATION_KEY");
    } else {
      assert.equal(request.parameters.sendBody, undefined);
    }
    if (file === "download-video") assert.equal(request.parameters.options.response.response.responseFormat, "file");
  }
});
