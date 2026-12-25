#!/usr/bin/env node
/**
 * REA MCP 白名单代理
 *
 * 把 `rea --mcp`（229 个工具）包一层，只向客户端暴露 tools.json 里列出的工具。
 * 多数客户端不支持延迟加载工具定义，229 个工具的 JSON Schema 约占 75k tokens，且每次
 * 请求都会带上；白名单把这一开销压到 ~15k。
 *
 * 协议：MCP stdio，双方都是 newline-delimited JSON。
 *
 * 做法：**只改 tools/list 的响应**，别的原样透传。
 *   客户端 tools/list ──(原样，含 _meta/游标)──> rea
 *   rea 的响应 ──(过滤 result.tools)──> 客户端
 * 不在代理里自己发任何请求，因此与协议修订无关：新版客户端用 2026-07-28
 * （server/discover + subscriptions/listen，请求要带 _meta 信封），早期客户端用
 * initialize + 2025-11-25；两种都只是被透传。
 *
 * 配置（env）：
 *   REA_BIN         rea 可执行文件（默认 `rea`）
 *   REA_ALLOWLIST   tools.json 路径（默认与本文件同目录）
 *   REA_ARGS        传给 rea 的参数（默认 `--mcp`）
 *   REA_PROXY_LOG   调试日志路径；设为 off 关闭（默认 ./proxy.log）
 *
 * 白名单里写错的工具名不会阻断连接，只在 stderr 与日志里点名。
 */
import { spawn } from 'node:child_process';
import { appendFileSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import readline from 'node:readline';

const HERE = dirname(fileURLToPath(import.meta.url));
const REA_BIN = process.env.REA_BIN || 'rea';
const REA_ARGS = (process.env.REA_ARGS || '--mcp').split(/\s+/).filter(Boolean);
const ALLOWLIST = process.env.REA_ALLOWLIST || join(HERE, 'tools.json');
const LOG_PATH = process.env.REA_PROXY_LOG || join(HERE, 'proxy.log');

const log = (msg) => process.stderr.write(`[rea-mcp-proxy] ${msg}\n`);
const debug = (entry) => {
  if (process.env.REA_PROXY_LOG === 'off') return;
  try {
    appendFileSync(LOG_PATH, `${new Date().toISOString()} [${process.pid}] ${entry}\n`);
  } catch {
    /* 日志失败不能影响协议 */
  }
};
const brief = (value, max = 200) => {
  const text = typeof value === 'string' ? value : JSON.stringify(value);
  return text.length > max ? `${text.slice(0, max)}…` : text;
};

/** @type {Set<string>} */
const allow = new Set(
  JSON.parse(readFileSync(ALLOWLIST, 'utf8')).tools.map((name) => String(name)),
);
/** 白名单里当前服务器没有的名字，连上后报一次。 */
const missing = new Set(allow);

const child = spawn(REA_BIN, REA_ARGS, {
  stdio: ['pipe', 'pipe', 'pipe'],
  env: process.env,
  windowsHide: true,
});

child.stderr.on('data', (chunk) => {
  debug(`rea stderr: ${brief(String(chunk))}`);
  process.stderr.write(chunk);
});
child.on('exit', (code, signal) => {
  debug(`rea exited code=${code ?? 'null'} signal=${signal ?? 'none'}`);
  log(`rea exited (code=${code ?? 'null'}, signal=${signal ?? 'none'})`);
  process.exit(code ?? 1);
});
child.on('error', (error) => {
  debug(`spawn error: ${error.message}`);
  log(`spawn error: ${error.message}`);
  process.exit(1);
});
debug(`start rea=${REA_BIN} args=${REA_ARGS.join(' ')} allowlist=${ALLOWLIST} cwd=${process.cwd()}`);

const send = (obj) => child.stdin.write(`${JSON.stringify(obj)}\n`);
const toClient = (obj) => process.stdout.write(`${JSON.stringify(obj)}\n`);

/** 客户端发起、等待被过滤响应的 tools/list 请求 id。 */
const listIds = new Set();
/** 子进程发起的请求 id（服务端 -> 客户端方向），其响应要送回子进程。 */
const serverRequestIds = new Set();

/** 服务端 -> 客户端：过滤 tools/list 响应，其余原样。 */
function handleChildLine(line) {
  let msg;
  try {
    msg = JSON.parse(line);
  } catch {
    log('dropping non-JSON line from rea');
    return;
  }

  const isResponse = msg.id !== undefined && msg.method === undefined;

  if (isResponse && listIds.delete(String(msg.id))) {
    const tools = msg.result?.tools;
    if (Array.isArray(tools)) {
      for (const tool of tools) missing.delete(tool.name);
      const kept = tools.filter((tool) => allow.has(tool.name));
      debug(`tools/list id=${msg.id}: ${tools.length} offered -> ${kept.length} kept`);
      msg.result.tools = kept;
    }
    toClient(msg);
    return;
  }

  if (msg.method !== undefined && msg.id !== undefined) serverRequestIds.add(String(msg.id));
  if (msg.method !== undefined) debug(`<- rea ${msg.method}`);
  toClient(msg);
}

/** 客户端 -> 服务端：标记 tools/list 请求，响应回来时过滤。 */
function handleClientLine(line) {
  let msg;
  try {
    msg = JSON.parse(line);
  } catch {
    return;
  }

  // 对服务端请求的响应：送回子进程，不能当新请求转发。
  if (msg.id !== undefined && msg.method === undefined && serverRequestIds.delete(String(msg.id))) {
    send(msg);
    return;
  }

  if (msg.method === 'tools/list' && msg.id !== undefined) {
    listIds.add(String(msg.id));
    debug(`-> rea tools/list id=${msg.id}`);
    send(msg);
    return;
  }

  debug(`-> rea ${msg.method ?? brief(msg)}${msg.id !== undefined ? ` id=${msg.id}` : ''}`);
  send(msg);

  if (msg.method === 'subscriptions/listen' || msg.method === 'initialize') {
    // 连接已建立；稍后若仍有白名单名字未被服务器提供，点出来。
    setTimeout(() => {
      if (missing.size > 0) log(`allowlist names not offered by rea: ${[...missing].join(', ')}`);
    }, 3000).unref();
  }
}

readline.createInterface({ input: process.stdin, crlfDelay: Infinity }).on('line', (line) => {
  if (line.trim() === '') return;
  handleClientLine(line);
});

readline.createInterface({ input: child.stdout, crlfDelay: Infinity }).on('line', (line) => {
  if (line.trim() === '') return;
  handleChildLine(line);
});

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => child.kill(signal));
}

process.stdin.on('end', () => {
  debug('client stdin ended');
  child.stdin.end();
});

process.on('uncaughtException', (error) => {
  debug(`uncaught: ${error?.stack || error}`);
  process.exit(1);
});
process.on('unhandledRejection', (error) => {
  debug(`unhandled rejection: ${error?.stack || error}`);
});
