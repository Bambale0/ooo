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
