---
name: ctf2-web
description: 公开练习 Web 实例的标准处理流程：读取入口与源码线索、枚举端点、构造最小请求验证参数行为、归档证据并写报告。用于用户给出的 *.env.ctf2.wetolink.com 实例或本地练习服务。
---

# ctf2-web

## 输入

- `BASE`：用户给出的实例地址（如 `https://xxxx.env.ctf2.wetolink.com` 或本地映射地址）
- 题目要求的答案字符串、输出目录：`靶场与CTF/<challenge>/`

## 流程

1. **读题与存活**
   ```bash
   curl -sk -D evidence/index.head -o evidence/index.html "$BASE/"
   curl -sk "$BASE/robots.txt" -o evidence/robots.txt
   ```
   看响应头（Server、X-Powered-By）、HTML 注释、JS 引用。

2. **找源码与入口**
   - 常见位置：`?source`、`source.php`、`.bak`、`.swp`、`.git/HEAD`、`robots.txt`。
   - PHP 源码读取：
     `curl -sk "$BASE/index.php?file=php://filter/convert.base64-encode/resource=source.php" | base64 -d`
   - 源码到手后逐行分析：输入参数、过滤条件、include/readfile、比较运算、反序列化、模板渲染。

3. **最小验证**
   - 先发基线请求，再发单点变异请求，对比状态码、长度与响应体：
     ```bash
     curl -sk -o evidence/base.out -w '%{http_code} %{size_download}\n' "$BASE/?file=source.php"
     curl -sk -o evidence/probe.out -w '%{http_code} %{size_download}\n' "$BASE/?file=hint.php"
     diff -u evidence/base.out evidence/probe.out | head -60
     ```
   - 每次只改一个变量；请求与响应落盘。

4. **取得答案**
   - 方法由源码逻辑决定；把最终请求保存为 `repro.sh`，原始响应保存为 `evidence/result.txt`。
   - 结果较长时只保留需要的字段，写入 `REPORT.md`。

5. **归档**
   - `REPORT.md`：实例地址、分析结论、关键请求、复现命令、答案。
   - 可复现脚本：`exp.py` 或 `repro.sh`；原始证据放 `evidence/`。

## 输出约束

- 长输出写文件，回复只给摘要 + 路径。
- 每个结论附命令、退出码、证据路径。
