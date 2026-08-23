# LiveCV

LiveCV 是一个本地优先的 AI 简历与模拟面试工作台。它可以通过对话生成简历，也可以导入
PDF、DOCX、TXT 或 Markdown 简历，并为每位候选人建立相互隔离的检索知识库。

## 功能

- 对话式简历生成与 Markdown 草稿
- 候选人隔离的 SQLite FTS5 RAG
- 带检索证据和处理轨迹的 SSE 流式问答
- 简历深挖与 JD 定向模拟面试
- 回答诊断、简历分析、JD 匹配与能力雷达
- 浏览器或服务端 ASR/TTS
- 运行时 LLM、ASR、TTS 模型配置
- Agent 工作单、收窄授权和哈希链审计
- 无 API Key 的本地规则降级模式

## 架构

```text
Next.js :3000
  └── HTTP / SSE
        └── FastAPI :8000
              ├── Resume Studio
              ├── Candidate-isolated RAG
              ├── Interview / Diagnosis
              ├── LLM / ASR / TTS gateway
              ├── SQLite livecv.db
              └── VALID responsibility ledger
```

后端使用 Python 3.10+、FastAPI、SQLite WAL/FTS5 和 HTTPX；前端使用 Next.js 16、
React 19 和 TypeScript。更多设计细节见 [架构说明](docs/ARCHITECTURE.md)。

## 快速开始

需要 Python 3.10+、Node.js 20.9+ 和 npm。

启动后端：

```bash
cd backend
python -m venv .venv

# Linux / macOS
source .venv/bin/activate

# Windows PowerShell
# .\.venv\Scripts\Activate.ps1

python -m pip install -e ".[dev]"
python -m uvicorn app.main:app --reload --port 8000
```

另开终端启动前端：

```bash
cd web
npm ci
npm run dev
```

打开 <http://localhost:3000>。OpenAPI 文档位于 <http://localhost:8000/docs>。

默认 LLM 使用本地规则，ASR/TTS 使用浏览器能力，不需要 API Key。需要连接远程模型时，
可在网页“模型控制台”中填写 OpenAI 兼容接口；读取配置时不会向浏览器回传明文 Key。

## 配置

复制环境变量模板并按需修改：

```bash
cp .env.example .env
```

常用变量：

| 变量 | 默认值 | 用途 |
|---|---|---|
| `LIVECV_DATABASE_PATH` | `~/.LiveCV/v1.3/livecv.db` | 产品数据库 |
| `LIVECV_RESPONSIBILITY_DIR` | `~/.LiveCV/v1.3/responsibility` | 责任账本与本地密钥 |
| `LIVECV_LLM_API_KEY` | 空 | 远程 LLM Key |
| `LIVECV_LLM_BASE_URL` | OpenAI `/v1` | OpenAI 兼容地址 |
| `LIVECV_ENABLE_EMBEDDINGS` | `false` | 启用向量重排 |
| `LIVECV_TRUST_PRINCIPAL_HEADER` | `false` | 信任网关注入的主体头 |

环境变量只提供首次默认值。通过网页保存的模型配置存储在本地 SQLite，并立即生效。

## Docker

```bash
cp .env.example .env
docker compose up -d --build
```

默认只绑定宿主机 `127.0.0.1`。项目没有内置登录系统，不要直接将端口暴露到公网。

## 测试

```bash
cd backend
python -m pytest -q
python -m ruff check app tests valid_agent

cd ../web
npm run typecheck
npm run build
npm audit --audit-level=moderate
```

Linux、macOS 或 WSL 还可运行真实 HTTP 烟雾测试：

```bash
LIVECV_PYTHON=/path/to/python ./scripts/smoke-test.sh
```

## 数据与安全

- 简历、对话、诊断和模型配置默认保存在用户目录，不写入仓库。
- 每次 RAG 查询均带 `candidate_id`，避免候选人之间串库。
- 远程 LLM/ASR/TTS 会把相应文本或音频发送给配置的服务商。
- `X-LiveCV-Principal` 不是登录机制；只有可信网关完成身份验证和请求头清理后才能启用。
- 当前密钥存储适合单机开发。生产环境应使用 Secret Manager/KMS，并增加登录、对象级授权、限流和审计。

安全问题请按 [安全策略](SECURITY.md) 私下报告。

## 贡献

参见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## License

[MIT](LICENSE) © 2026 qcllhys
