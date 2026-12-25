#!/usr/bin/env node
/**
 * HexStrike AI MCP 压缩代理
 * ------------------------------------------------------------------
 * 为什么存在：hexstrike_mcp 的 tools/list 返回 150 个工具，约 145 KB / 36k tokens。
 * 全部塞进客户端的 system prompt 每轮都要付这笔钱。这个代理只对外暴露 4 个元工具
 * （find / call / exec / health），把 150 个工具留在子进程里按需检索调用。
 * 与常见的 find_tools + call_tool 元工具路由同一套思路。
 *
 * 拓扑：
 *   客户端 --stdio(JSON-RPC)-->  本代理  --stdio-->  ssh kali-vm hexstrike_mcp
 *                                                     |
 *                                                     +--> http://127.0.0.1:8888
 *
 * 环境变量：
 *   HS_SSH_HOST   默认 kali-vm（~/.ssh/config 别名）
 *   HS_SERVER     默认 http://127.0.0.1:8888（在 Kali 内部解析）
 *   HS_MAX_OUTPUT 单次工具输出字符上限，默认 60000
 *   HS_LOG        日志路径，默认 ~/.ctf-duo/hexstrike-mcp/proxy.log
 */
import { spawn } from 'node:child_process';
import { createInterface } from 'node:readline';
import { appendFileSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { homedir } from 'node:os';

const SSH_HOST = process.env.HS_SSH_HOST || 'kali-vm';
const SERVER = process.env.HS_SERVER || 'http://127.0.0.1:8888';
const MAX_OUTPUT = Number(process.env.HS_MAX_OUTPUT || 60000);
const LOG_PATH = process.env.HS_LOG || join(homedir(), '.ctf-duo', 'hexstrike-mcp', 'proxy.log');
const CALL_TIMEOUT_MS = Number(process.env.HS_CALL_TIMEOUT_MS || 900000);

function log(msg) {
  try {
    mkdirSync(dirname(LOG_PATH), { recursive: true });
    appendFileSync(LOG_PATH, `[${new Date().toISOString()}] ${msg}\n`);
  } catch { /* 日志失败不影响主流程 */ }
}

// ────────────────────────── 子进程：hexstrike MCP ──────────────────────────
class HexChild {
  constructor() {
    this.proc = null;
    this.nextId = 1;
    this.pending = new Map();
    this.ready = null;
    this.toolsCache = null;
    this.toolsCacheAt = 0;
  }

  start() {
    if (this.proc) return;
    log(`spawn: ssh ${SSH_HOST} hexstrike_mcp --server ${SERVER}`);
    // -T 禁用 TTY（否则 ssh 会污染 stdout）；BatchMode 防止密码提示卡住管道
    this.proc = spawn('ssh', [
      '-T',
      '-o', 'BatchMode=yes',
      '-o', 'ConnectTimeout=10',
      '-o', 'ServerAliveInterval=30',
      SSH_HOST,
      'hexstrike_mcp', '--server', SERVER,
    ], { stdio: ['pipe', 'pipe', 'pipe'] });

    this.proc.stderr.on('data', (b) => log(`child stderr: ${String(b).trim().slice(0, 800)}`));

    const rl = createInterface({ input: this.proc.stdout });
    rl.on('line', (line) => {
      const s = line.trim();
      if (!s) return;
      let msg;
      try { msg = JSON.parse(s); } catch { log(`child non-JSON: ${s.slice(0, 300)}`); return; }
      if (msg.id !== undefined && this.pending.has(msg.id)) {
        const { resolve, reject, timer } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        clearTimeout(timer);
        if (msg.error) reject(new Error(`${msg.error.message || 'child error'} (code ${msg.error.code})`));
        else resolve(msg.result);
      }
      // 通知（logging 等）丢弃：它们只会让客户端的日志噪音变大
    });

    const gone = (why) => {
      log(`child 退出: ${why}`);
      for (const { reject, timer } of this.pending.values()) {
        clearTimeout(timer);
        reject(new Error(`hexstrike child 已退出: ${why}`));
      }
      this.pending.clear();
      this.proc = null;
      this.ready = null;
      this.toolsCache = null;
    };
    this.proc.on('exit', (code, sig) => gone(`exit code=${code} signal=${sig}`));
    this.proc.on('error', (e) => gone(`spawn error: ${e.message}`));
  }

  request(method, params, timeoutMs = CALL_TIMEOUT_MS) {
    this.start();
    const id = this.nextId++;
    const payload = { jsonrpc: '2.0', id, method, params };
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`hexstrike 请求超时 ${timeoutMs}ms: ${method}`));
      }, timeoutMs);
      timer.unref?.();
      this.pending.set(id, { resolve, reject, timer });
      try {
        this.proc.stdin.write(JSON.stringify(payload) + '\n');
      } catch (e) {
        this.pending.delete(id);
        clearTimeout(timer);
        reject(e);
      }
    });
  }

  notify(method, params = {}) {
    this.start();
    try { this.proc.stdin.write(JSON.stringify({ jsonrpc: '2.0', method, params }) + '\n'); } catch { /* ignore */ }
  }

  async ensureReady() {
    if (this.ready) return this.ready;
    this.ready = (async () => {
      await this.request('initialize', {
        protocolVersion: '2024-11-05',
        capabilities: {},
        clientInfo: { name: 'ctf-duo-hexstrike-proxy', version: '1.0.0' },
      }, 60000);
      this.notify('notifications/initialized');
      log('child 初始化完成');
    })();
    try { await this.ready; } catch (e) { this.ready = null; throw e; }
    return this.ready;
  }

  async listTools() {
    const now = Date.now();
    if (this.toolsCache && now - this.toolsCacheAt < 300000) return this.toolsCache;
    await this.ensureReady();
    const r = await this.request('tools/list', {}, 120000);
    this.toolsCache = r?.tools || [];
    this.toolsCacheAt = now;
    log(`tools/list: ${this.toolsCache.length} 个`);
    return this.toolsCache;
  }

  async callTool(name, args) {
    await this.ensureReady();
    const r = await this.request('tools/call', { name, arguments: args || {} });
    const parts = Array.isArray(r?.content) ? r.content : [];
    let text = parts.filter((p) => p?.type === 'text').map((p) => p.text).join('\n');
    if (!text && r) text = JSON.stringify(r);
    if (text.length > MAX_OUTPUT) {
      text = text.slice(0, MAX_OUTPUT) +
        `\n…[已截断：原文 ${text.length} 字符，上限 ${MAX_OUTPUT}。需要更多请用 hs_exec 自己 grep/head]`;
    }
    return { text, isError: Boolean(r?.isError) };
  }
}

const child = new HexChild();

// ────────────────────────── 对外暴露的 4 个工具 ──────────────────────────
function oneLine(s, n = 150) {
  const t = String(s || '').replace(/\s+/g, ' ').trim();
  return t.length > n ? t.slice(0, n) + '…' : t;
}

const TOOLS = [
  {
    name: 'hs_find_tools',
    description:
      '在 HexStrike 的 150 个渗透工具里检索（nmap/sqlmap/nuclei/ffuf/ghidra/hydra…）。' +
      '先在这里找到工具名，再用 hs_call 调用。query 留空则按分类列前 limit 个。',
    inputSchema: {
      type: 'object',
      properties: {
        query: { type: 'string', description: '关键词，可空格分隔多个，如 "sql 注入" 或 "nmap scan"' },
        limit: { type: 'number', description: '返回条数，默认 15，最大 50' },
      },
    },
  },
  {
    name: 'hs_call',
    description:
      '调用 HexStrike 的一个具名工具（参数名必须与 hs_find_tools 返回的 params 一致）。' +
      '长输出会被截断到 60000 字符。扫内网/靶场时用它。',
    inputSchema: {
      type: 'object',
      properties: {
        name: { type: 'string', description: '工具名，如 nmap_scan / sqlmap_scan / nuclei_scan' },
        arguments: { type: 'object', description: '该工具的参数对象' },
      },
      required: ['name'],
    },
  },
  {
    name: 'hs_exec',
    description:
      '在 Kali 虚拟机里执行一条任意 shell 命令并取回 stdout/stderr/exit code（HexStrike 的 execute_command）。' +
      '工具清单里没有的命令、或要自己拼管道的场合用它。',
    inputSchema: {
      type: 'object',
      properties: { command: { type: 'string', description: 'shell 命令' } },
      required: ['command'],
    },
  },
  {
    name: 'hs_health',
    description: 'HexStrike 服务端健康状态：可用工具数、缓存统计、执行遥测。',
    inputSchema: { type: 'object', properties: {} },
  },
];

async function dispatch(name, args) {
  switch (name) {
    case 'hs_find_tools': {
      const all = await child.listTools();
      const limit = Math.min(Number(args.limit) || 15, 50);
      const q = String(args.query || '').toLowerCase().trim();
      const terms = q ? q.split(/\s+/).filter(Boolean) : [];
      let hits = all;
      if (terms.length) {
        hits = all
          .map((t) => {
            const hay = `${t.name} ${t.description || ''}`.toLowerCase();
            const score = terms.reduce((s, term) => s + (t.name.toLowerCase().includes(term) ? 5 : 0) + (hay.includes(term) ? 2 : 0), 0);
            return { t, score };
          })
          .filter((x) => x.score > 0)
          .sort((a, b) => b.score - a.score)
          .map((x) => x.t);
      }
      const rows = hits.slice(0, limit).map((t) => {
        const props = t.inputSchema?.properties || {};
        const req = new Set(t.inputSchema?.required || []);
        const params = Object.keys(props).map((k) => (req.has(k) ? `${k}*` : k)).join(', ');
        return { name: t.name, summary: oneLine(t.description), params };
      });
      const note = hits.length > rows.length
        ? `\n（命中 ${hits.length} 个，仅显示前 ${rows.length} 个；用更具体的关键词或提高 limit）`
        : '';
      return { text: JSON.stringify(rows, null, 1) + note };
    }
    case 'hs_call': {
      if (!args.name) throw new Error('hs_call 需要 name');
      const r = await child.callTool(args.name, args.arguments || {});
      return { text: r.text, isError: r.isError };
    }
    case 'hs_exec': {
      if (!args.command) throw new Error('hs_exec 需要 command');
      const r = await child.callTool('execute_command', { command: args.command });
      return { text: r.text, isError: r.isError };
    }
    case 'hs_health': {
      const r = await child.callTool('server_health', {});
      return { text: r.text, isError: r.isError };
    }
    default:
      throw new Error(`未知工具 ${name}（只有 hs_find_tools / hs_call / hs_exec / hs_health）`);
  }
}

// ────────────────────────── MCP 服务端（本进程 stdio）──────────────────────────
function send(msg) {
  process.stdout.write(JSON.stringify(msg) + '\n');
}

const rl = createInterface({ input: process.stdin });
rl.on('line', async (line) => {
  const s = line.trim();
  if (!s) return;
  let req;
  try { req = JSON.parse(s); } catch { log(`client non-JSON: ${s.slice(0, 200)}`); return; }
  const { id, method, params } = req;
  const isRequest = id !== undefined && id !== null;

  try {
    if (method === 'initialize') {
      send({
        jsonrpc: '2.0', id,
        result: {
          protocolVersion: params?.protocolVersion || '2024-11-05',
          capabilities: { tools: { listChanged: false } },
          serverInfo: { name: 'hexstrike-compact', version: '1.0.0' },
          instructions:
            'HexStrike AI（Kali VM 内）压缩代理。4 个工具：hs_find_tools 检索 → hs_call 调用 → hs_exec 跑任意命令 → hs_health 看状态。',
        },
      });
      return;
    }
    if (method === 'notifications/initialized' || method?.startsWith('notifications/')) return;
    if (method === 'ping') { send({ jsonrpc: '2.0', id, result: {} }); return; }
    if (method === 'tools/list') {
      send({ jsonrpc: '2.0', id, result: { tools: TOOLS } });
      return;
    }
    if (method === 'tools/call') {
      const name = params?.name;
      const args = params?.arguments || {};
      log(`call ${name} ${JSON.stringify(args).slice(0, 300)}`);
      const out = await dispatch(name, args);
      send({
        jsonrpc: '2.0', id,
        result: {
          content: [{ type: 'text', text: out.text }],
          isError: Boolean(out.isError),
        },
      });
      return;
    }
    if (method === 'resources/list') { send({ jsonrpc: '2.0', id, result: { resources: [] } }); return; }
    if (method === 'prompts/list') { send({ jsonrpc: '2.0', id, result: { prompts: [] } }); return; }
    if (isRequest) send({ jsonrpc: '2.0', id, error: { code: -32601, message: `未实现: ${method}` } });
  } catch (e) {
    log(`error on ${method}: ${e.message}`);
    if (isRequest) {
      send({
        jsonrpc: '2.0', id,
        result: { content: [{ type: 'text', text: `HexStrike 调用失败: ${e.message}` }], isError: true },
      });
    }
  }
});

const shutdown = () => { try { child.proc?.kill(); } catch { /* ignore */ } process.exit(0); };
process.on('SIGTERM', shutdown);
process.on('SIGINT', shutdown);
process.stdin.on('end', shutdown);
log('proxy 启动');