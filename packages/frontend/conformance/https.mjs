// The signed suite runs this as pwuser on the isolated verification network.
// Only the Playwright child trusts this run's CA. No private key leaves the suite.
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { request } from "node:http";
import { createServer } from "node:https";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const origin = "https://127.0.0.1:8443";
const authority = new URL(origin).host;

export function destination(env) {
  const match = /^http:\/\/([a-z][a-z0-9-]{0,62}):([1-9][0-9]{0,4})$/.exec(env.TERP_TLS_UPSTREAM);
  if (!match || match[1] === "localhost" || Number(match[2]) > 65535 || env.TERP_E2E_BASE_URL !== origin) {
    throw new Error("Isolated HTTPS requires the runner's local origin and a single stack target");
  }
  return { hostname: match[1], port: Number(match[2]) };
}

function endToEnd(headers) {
  const omit = new Set(["connection", "proxy-connection", "keep-alive", "transfer-encoding",
    "proxy-authenticate", "proxy-authorization", "upgrade", "te", "trailer", "forwarded",
    ...(headers.connection ?? "").toLowerCase().split(",").map((v) => v.trim())]);
  return Object.fromEntries(Object.entries(headers)
    .filter(([name]) => !omit.has(name) && !name.startsWith("x-forwarded-")));
}

export function relay(target, incoming, reply) {
  if (incoming.headers.host !== authority || !/^\/(?!\/)/.test(incoming.url)) {
    reply.writeHead(400).end();
    return;
  }
  // Pass the path as data. Never resolve a supplied URL or follow a redirect.
  const upstream = request({
    ...target, method: incoming.method, path: incoming.url,
    headers: { ...endToEnd(incoming.headers), host: authority, "x-forwarded-proto": "https" },
  }, (response) => {
    reply.writeHead(response.statusCode, endToEnd(response.headers));
    response.on("error", () => reply.destroy());
    response.pipe(reply);
  });
  upstream.on("error", () => {
    if (reply.headersSent) reply.destroy();
    else reply.writeHead(502).end();
  });
  reply.on("close", () => upstream.destroy());
  incoming.on("error", () => upstream.destroy());
  incoming.pipe(upstream);
}

function identity(home) {
  const run = (binary, ...args) => execFileSync(binary, args, {
    cwd: home, env: { HOME: home, PATH: process.env.PATH }, stdio: "ignore",
  });
  const key = ["-newkey", "rsa:2048", "-nodes", "-new"];
  run("openssl", "req", ...key, "-x509", "-days", "1", "-subj", "/CN=Temporary verification CA",
    "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0", "-addext", "keyUsage=critical,keyCertSign",
    "-keyout", "ca.key", "-out", "ca.crt");
  run("openssl", "req", ...key, "-subj", "/CN=127.0.0.1", "-keyout", "web.key", "-out", "web.csr");
  writeFileSync(join(home, "leaf"), [
    "subjectAltName=IP:127.0.0.1", "basicConstraints=critical,CA:FALSE", "extendedKeyUsage=serverAuth",
  ].join("\n"));
  run("openssl", "x509", "-req", "-in", "web.csr", "-CA", "ca.crt", "-CAkey", "ca.key",
    "-CAcreateserial", "-days", "1", "-out", "web.crt", "-extfile", "leaf");
  rmSync(join(home, "ca.key"));
  const tls = { key: readFileSync(join(home, "web.key")), cert: readFileSync(join(home, "web.crt")) };
  rmSync(join(home, "web.key"));
  for (const relative of [".pki/nssdb", ".local/share/pki/nssdb"]) {
    const db = join(home, relative);
    mkdirSync(db, { recursive: true, mode: 0o700 });
    run("certutil", "-N", "--empty-password", "-d", "sql:" + db);
    run("certutil", "-A", "-d", "sql:" + db, "-n", "Verification", "-t", "C,,", "-i", "ca.crt");
  }
  return tls;
}

async function verify() {
  const target = destination(process.env);
  const home = mkdtempSync(join(tmpdir(), "verify-"));
  let server;
  try {
    server = createServer(identity(home), (req, res) => relay(target, req, res));
    server.listen(8443, "127.0.0.1");
    await once(server, "listening");
    const child = spawn("/suite/node_modules/.bin/playwright", ["test"], {
      stdio: "inherit", env: { ...process.env, HOME: home, NODE_EXTRA_CA_CERTS: join(home, "ca.crt") },
    });
    const [code] = await once(child, "exit");
    process.exitCode = code ?? 1;
  } finally {
    server?.close();
    server?.closeAllConnections();
    rmSync(home, { recursive: true, force: true });
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  verify().catch(() => {
    console.error("Could not run isolated HTTPS verification. Check the runner, trust tools and suite lock.");
    process.exitCode = 1;
  });
}
