# LiveCV v1.3 架构说明

## 1. 设计目标

v1.3 将“生成简历、把简历变成 Agent、模拟面试、责任追溯”做成同一产品流程，同时满足：

- 无模型 Key 也能完成端到端演示；
- 每份简历检索隔离，回答必须有证据；
- 面试会话持久化，进程重启不会丢状态；
- Agent 鉴权不进入推理循环，不增加提示词和上下文负担；
- 保留 v1.1 的诊断、简历分析、JD 匹配、雷达、ASR/TTS 和模型配置接口。

## 2. 运行单元

生产部署仍只有两个对外进程：

1. Next.js Web（默认 3000）；
2. FastAPI API（默认 8000）。

VALID 核心以进程内侧车方式运行，但使用独立 `responsibility.db` 和密钥目录。它不调用 LLM，未来
可按相同接口拆成独立服务。SQLite FTS5 是默认 RAG 后端；Embedding 只负责可选重排。

## 3. 领域对象

```text
Principal（责任人）
  └─ Orchestrator Agent
      ├─ Resume Writer Agent ─ Resume Draft ─ finalize ─┐
      ├─ Candidate Agent ─ Candidate ─ Resume Chunks    ├─ Candidate
      ├─ Career Coach Agent ─ Diagnosis/JD/Radar        │
      ├─ Interviewer Agent ─ Interview Session          │
      └─ Evaluator Agent ─ Diagnosis/Report             │
                                                       ┘
```

业务对象与 Agent 通过 `agent_bindings(entity_type, entity_id, role)` 绑定。表中保存工作单和 mandate
关联，API 返回时主动删除令牌字段。

## 4. 对话生成简历时序

```text
用户              Resume Writer             SQLite             Candidate/RAG
 │ 创建草稿              │                      │                     │
 ├──────────────────────>│ 创建身份和收窄授权    │                     │
 │ 回答一组问题           │                      │                     │
 ├──────────────────────>│ 请求级证明 + 授权      │                     │
 │                       ├─保存事实/生成草稿────>│                     │
 │<──────────────────────┤ 返回下一问和预览        │                     │
 │ 点击生成 Agent         │                      │                     │
 ├──────────────────────>│ resume:finalize       │                     │
 │                       ├───────────────────────────────────────────>│
 │                       │                  建 Candidate、分块、FTS5、Agent
 │<──────────────────────┤ 返回候选人工作台        │                     │
```

本地规则模式按六组固定信息采集，保证流程确定性。启用在线 LLM 后，模型只负责更自然的追问和文案
整理；结构化状态仍由服务器保存，模型失败会回退，不会丢草稿。

## 5. RAG 隔离

每条 `resume_chunks` 都有强制 `candidate_id`，FTS 查询和回退查询均追加候选人过滤。检索过程：

1. 从问题提取中英文关键词；
2. FTS5/BM25 召回当前候选人片段；
3. 若开启 Embedding，以 `0.65 * lexical + 0.35 * semantic` 重排；
4. 将前四条证据放入候选人 Agent 提示词；
5. 没有证据时明确拒绝编造。

当前规模是一人一份简历的本地产品，SQLite 比额外 Chroma 服务更易部署。若需要多机和百万级
向量，再在 `resume_rag.py` 后增加后端适配器；切换时必须继续使用 candidate metadata 过滤或
物理 collection 隔离。

## 6. 自适应面试

`interview_sessions` 持久化题目、回答、诊断、当前下标、面试类型、难度、JD 与题目焦点：

```text
start -> questioning -> submit answer -> evaluating
                                    ├─ score < 65 -> adaptive follow-up
                                    ├─ has next   -> questioning
                                    └─ no next    -> completed -> report
```

- `resume`：自我介绍、简历技能、项目、系统设计、故障处理和结果；
- `job`：额外抽取 JD 关键词、岗位场景和能力缺口；
- Interviewer 只能 `interview:question` 和读取限定简历；
- Evaluator 只能 `interview:evaluate/report`，不能冒充候选人或改知识库。

## 7. 责任鉴权

每个任务先创建 Work Order，再给 Orchestrator 根授权，由它向业务 Agent 委派等于或更小的范围。
每次动作包含：`agent_id + mandate_id + action + normalized resource + body SHA-256 + timestamp + nonce`
和 Agent 密钥签名。

网关本地检查：签名、持有密钥、时钟窗口、nonce 重放、撤销谱系、capability、resource 和额度。
授权事件和结果事件进入哈希链：

```text
event_hash[n] = SHA256(canonical_json(event[n], previous_hash[n]))
previous_hash[n] = event_hash[n-1]
```

LLM 输出和简历正文不会明文复制进责任库，只保存输入/输出摘要哈希；产品正文仍在 `livecv.db`。

## 8. 数据表

`livecv.db`：

- `candidates`, `resume_chunks`, `resume_chunks_fts`；
- `conversations`, `messages`；
- `resume_drafts`, `resume_draft_messages`；
- `interview_sessions`, `diagnoses`；
- `agent_bindings`, `app_settings`。

`responsibility.db`：

- `principals`, `agents`, `work_orders`, `mandates`, `audit_events`。

密钥单独保存在 `responsibility/keys/`，不会进入业务数据库或前端响应。

## 9. API 分组

- `/api/resume-drafts/*`：草稿创建、对话、预览、finalize；
- `/api/candidates/*`：导入、候选人聊天、知识库、分析能力；
- `/api/interviews/*`：开始、回答、报告、Markdown 导出；
- `/api/responsibility/*`：实体 Agent、工作单责任报告、审计验证；
- `/api/settings/models/*`：运行时 LLM/ASR/TTS；
- `/api/audio/*`：转写和合成。

## 10. 安全与扩展边界

- CORS 不是登录；公网部署必须增加反向代理、OIDC 和服务端用户会话；
- 默认忽略 `X-LiveCV-Principal`。仅当可信网关已验证用户、清理外部同名头并重新注入 subject 时，
  才能开启 `LIVECV_TRUST_PRINCIPAL_HEADER=true`；
- 本地 HMAC 只适合同一可信域，跨域使用 Ed25519 + KMS/HSM；
- API Key 当前保存在权限受限的本地 SQLite，生产环境建议换系统钥匙串或 Secret Manager；
- 哈希链能发现事后篡改，不等于远程时间戳或第三方公证；高合规场景可定期把链头锚定到外部日志。
