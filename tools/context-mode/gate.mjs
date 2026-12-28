// Restrict the upstream stdio protocol uniformly across clients. No host I/O.
import { spawn } from "node:child_process";
import { createInterface } from "node:readline";
import references from "./references.json" with { type: "json" };

const agent = process.argv[2] === "--codex" ? "codex" : "claude-code";
const server = spawn(process.execPath, ["/opt/package/server.mjs", "--agent", agent], {
  env: { HOME: "/tmp", CONTEXT_MODE_DATA_DIR: "/tmp/index", PATH: "/usr/local/bin:/usr/bin:/bin" },
  stdio: ["pipe", "pipe", "ignore"],
});
const limit = 4 * 1024 * 1024;
const pending = new Map();
const stop = () => process.exit(1);
server.on("exit", code => process.exit(code ?? 1));
server.stdin.on("error", stop);
setTimeout(stop, 30 * 60_000);
process.on("uncaughtException", stop);
let closed = false;
const fields = { ctx_index: "content", ctx_search: "queries" };
const indexed = new Set();

// Backstop for obvious mistakes only. Admit public or reviewed aggregate input upstream.
function safe(text) {
  return typeof text === "string" && text.trim() && Buffer.byteLength(text) <= limit &&
    !/vault|\.env\b|\.dpapi|private[_ -]?(?:key|dataset)|protected[_ -]?document/i.test(text) &&
    !/bearer\s|(?:password|secret|api[_-]?key|token)["']?\s*[:=]|(?:gh[pousr]_|github_pat_|sk-|hf_)[\w-]{16,}/i.test(text) &&
    !/[\w.+-]@[\w.-]+\.\w+|[A-Z]:[\\/]|\/(?:home|Users)\//i.test(text);
}

function forward({ id, method, params = {} }) {
  if (method === "notifications/initialized") {
    server.stdin.write(JSON.stringify({ jsonrpc: "2.0", method }) + "\n");
    return;
  }
  if (id === undefined) return;
  if (!(Number.isSafeInteger(id) || (typeof id === "string" && id.length <= 128)) ||
      pending.has(id) || pending.size >= 16) stop();
  let clean = {};
  let search;
  if (method === "initialize") {
    clean = { protocolVersion: "2025-06-18", capabilities: {},
      clientInfo: { name: "local", version: "1" } };
    if (/^\d{4}-\d{2}-\d{2}$/.test(params.protocolVersion))
      clean.protocolVersion = params.protocolVersion;
  } else if (method === "tools/call") {
    const { name, arguments: args } = params;
    if (typeof name !== "string" || !Object.hasOwn(fields, name) || !args) throw Error();
    const ref = args.reference;
    if (ref !== undefined && (name !== "ctx_search" || typeof ref !== "string" ||
        !Object.hasOwn(references, ref))) throw Error();
    if (Object.keys(args).length !== (ref === undefined ? 1 : 2)) throw Error();
    const value = args[fields[name]];
    if (name === "ctx_index" ? !safe(value) :
        !(Array.isArray(value) && value.length && value.length <= 12 &&
          value.every(q => safe(q) && q.length <= 256))) throw Error();
    clean = { name, arguments: { [fields[name]]: value } };
    if (name === "ctx_search") clean.arguments.source = ref ?? "content";
    // Index only on first use. No caller-supplied path, URL or source label.
    if (ref && !indexed.has(ref)) {
      if (!safe(references[ref])) throw Error();
      search = clean;
      clean = { name: "ctx_index", arguments: { content: references[ref], source: ref } };
    }
  } else if (!["tools/list", "ping"].includes(method)) throw Error();
  pending.set(id, { method, search, timer: setTimeout(stop, 30_000) });
  server.stdin.write(JSON.stringify({ jsonrpc: "2.0", id, method, params: clean }) + "\n");
}

const queries = process.argv.slice(agent === "codex" ? 3 : 2);
const call = (id, name, args) => forward({ id, method: "tools/call", params: { name, arguments: args } });
let content = "";
createInterface({ input: server.stdout }).on("line", line => {
  const msg = JSON.parse(line);
  const request = pending.get(msg.id);
  if (!request) return;
  if (request.search && msg.result && !msg.result.isError) {
    const params = request.search;
    indexed.add(params.arguments.source);
    delete request.search;
    server.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: msg.id, method: "tools/call", params }) + "\n");
    return;
  }
  pending.delete(msg.id);
  clearTimeout(request.timer);
  const result = msg.result;
  if (queries.length) {
    if (!result || result.isError) stop();
    if (msg.id === 1) {
      forward({ method: "notifications/initialized" });
      call(2, "ctx_index", { content });
    } else if (msg.id === 2) call(3, "ctx_search", { queries });
    else {
      process.stdout.write(result.content.map(item => item.text).join("\n") + "\n", () => process.exit(0));
    }
    return;
  }
  if (result && request.method === "initialize") {
    delete result.instructions;
    result.capabilities = { tools: {} };
  }
  if (result && request.method === "tools/list") {
    result.tools = result.tools.filter(t => Object.hasOwn(fields, t.name)).map(t => {
      const key = fields[t.name];
      const properties = { [key]: t.inputSchema.properties[key] };
      if (t.name === "ctx_search") properties.reference = { type: "string", enum: Object.keys(references) };
      return { name: t.name, description: t.name === "ctx_search"
          ? "Search numbered public dependency documentation by reference, or session text if omitted. Batch short keywords."
          : "Index reviewed non-sensitive text in this session only.",
        annotations: { readOnlyHint: t.name === "ctx_search", openWorldHint: false },
        inputSchema: { type: "object", properties,
          required: [key], additionalProperties: false } };
    });
  }
  process.stdout.write(JSON.stringify(msg) + "\n", () => {
    if (closed && !pending.size) process.exit(0);
  });
});

process.stdin.setEncoding("utf8");
for await (const chunk of process.stdin) {
  content += chunk;
  if (content.length > limit * 2) stop();
  if (queries.length) continue;
  const lines = content.split("\n");
  content = lines.pop();
  for (const line of lines) {
    let msg;
    try {
      msg = JSON.parse(line);
      forward(msg);
    } catch {
      console.log(JSON.stringify({ jsonrpc: "2.0", id: msg?.id ?? null,
        error: { code: -32602, message: "Restricted Context Mode input" } }));
    }
  }
}
if (queries.length) {
  if (!safe(content) || queries.length > 12 || !queries.every(q => safe(q) && q.length <= 256)) stop();
  forward({ id: 1, method: "initialize" });
} else {
  closed = true;
  if (!pending.size) process.stdout.write("", () => process.exit(0));
}
