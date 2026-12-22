import assert from "node:assert/strict";
import { once } from "node:events";
import { createServer, request } from "node:http";
import test from "node:test";
import { destination, relay } from "./https.mjs";

const origin = "https://127.0.0.1:8443";
const env = { TERP_E2E_BASE_URL: origin, TERP_TLS_UPSTREAM: "http://web:8080" };
test("the launcher accepts only a single internal service and a loopback origin", () => {
  assert.deepEqual(destination(env), { hostname: "web", port: 8080 });
  for (const bad of [undefined, "http://other.test:80", "http://web:0", "http://web:65536",
    "http://localhost:80", "http://u@web:80", "http://web:8080/path", "http://web:80\n"]) {
    assert.throws(() => destination({ ...env, TERP_TLS_UPSTREAM: bad }));
  }
  assert.throws(() => destination({ ...env, TERP_E2E_BASE_URL: env.TERP_TLS_UPSTREAM }));
});

async function serve(t, handler) {
  const server = createServer(handler);
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => server.close());
  return { hostname: "127.0.0.1", port: server.address().port };
}

test("relay only forwards relative requests and never follows upstream redirects", async (t) => {
  let calls = 0;
  const target = await serve(t, (req, res) => {
    calls++;
    assert.equal(req.url, "/api?q=1");
    assert.equal(req.headers["x-forwarded-proto"], "https");
    assert.equal(req.headers["x-forwarded-for"], undefined);
    assert.equal(req.headers["x-secret"], undefined);
    res.writeHead(307, { location: "https://example.invalid/", "set-cookie": ["a=1", "b=2"] });
    req.pipe(res);
  });
  const proxy = await serve(t, (req, res) => relay(target, req, res));
  async function send(path, host = new URL(origin).host) {
    const req = request({ ...proxy, method: "POST", path,
      headers: { host, "x-forwarded-for": "bad", connection: "x-secret", "x-secret": "bad" } });
    req.end("body");
    const [response] = await once(req, "response");
    let body = "";
    for await (const chunk of response) body += chunk;
    return { status: response.statusCode, cookies: response.headers["set-cookie"], body };
  }
  assert.equal((await send("http://example.invalid/")).status, 400);
  assert.equal((await send("//example.invalid/")).status, 400);
  assert.equal((await send("/", "example.invalid")).status, 400);
  assert.deepEqual(await send("/api?q=1"), { status: 307, cookies: ["a=1", "b=2"], body: "body" });
  assert.equal(calls, 1);
});
