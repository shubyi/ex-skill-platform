# 拾忆 (Shiyi) Web App 平台完整技术方案

> **目标**：把 `therealXiaomanChu/ex-skill` 这类本地 Skill 生成器，产品化为一个普通用户可用的 Web App 平台：用户上传聊天记录、图片、语音或口述材料，系统生成一个可聊天、可纠偏、可进化的角色。

> **核心架构**：PostgreSQL 作为主业务库，ArangoDB 同时作为知识图谱库与向量知识库。PostgreSQL 是业务 source of truth；ArangoDB 承载 GraphRAG 检索视图，包括图谱节点、关系边与 embedding 向量索引。

> **推荐技术栈**：Next.js + FastAPI + PostgreSQL + ArangoDB Vector Index + ArangoDB Graph + Redis + S3/R2/OSS + Worker 队列 + LLM Provider。

---

## 1. 系统总体架构

### 1.1 产品目标

平台需要支持：

1. 用户注册、登录、订阅与额度管理。
2. 用户创建角色，例如“初恋”“前任”“朋友”“同事”。
3. 用户上传素材：
   - 微信聊天记录
   - QQ 聊天记录
   - 朋友圈/微博/小红书截图
   - 照片
   - 语音
   - PDF/文本/备忘录
   - 用户直接口述的记忆
4. 系统解析素材，抽取：
   - 共同经历
   - 时间线
   - 地点
   - 人物
   - 口头禅
   - 争吵模式
   - 情绪模式
   - 关系变化
5. 系统生成角色核心文件：
   - Persona
   - Relationship Memory
   - Correction Rules
   - Runtime Prompt
6. 用户与角色在线聊天。
7. 用户可以纠偏：
   - “ta 不会这样说”
   - “这句太客气了”
   - “ta 不会道歉”
   - “这里应该更冷淡”
8. 系统持续更新角色。
9. 支持版本管理和回滚。
10. 支持风控、删除、导出和隐私保护。

### 1.2 架构原则

1. PostgreSQL 是主库。
   - 所有用户、角色、素材、版本、会话、账单、审计日志都以 PostgreSQL 为准。

2. ArangoDB 是派生图谱。
   - 图谱由 PostgreSQL 中的实体、事件、记忆片段、人物关系构建。
   - 图谱损坏或 schema 改变时，可以从 PostgreSQL 重建。

3. 向量检索放 ArangoDB。
   - ArangoDB 同时承载 graph traversal 与 vector search，便于做 GraphRAG。
   - PostgreSQL 不启用向量扩展，只保存业务主数据和向量元数据状态。
   - 向量节点在 ArangoDB 中按 character_id、chunk_type、status 等字段过滤，并通过 vector index 做近邻召回。
   - 注意 ArangoDB Vector Index 需要 ArangoDB 3.12.4+，服务启动时启用 `--vector-index`；建议 3.12.9+。

4. 原始文件放对象存储。
   - 不把大文件直接塞进数据库。

5. 角色生成走异步流水线。
   - 上传后立即返回任务 ID。
   - 后台 Worker 逐步解析、抽取、生成、索引。

6. 所有 Persona 和 Memory 都要保留 evidence。
   - 每条结论尽量能追溯到原始材料或用户口述。

7. 风控内建，而不是后补。
   - 真实人物复刻、聊天记录上传、语音克隆都有合规风险。

---

## 2. 服务拆分

### 2.1 前端服务：Web App

建议技术栈：

- Next.js App Router
- TypeScript
- Tailwind CSS
- shadcn/ui
- React Query / TanStack Query
- Zustand 或 Jotai

核心页面：

1. 登录页
   - `/login`
   - `/signup`

2. Dashboard
   - `/dashboard`
   - 展示用户所有角色、任务状态、额度。

3. 角色创建页
   - `/characters/new`
   - 输入代号、基础信息、性格标签、关系说明。

4. 素材上传页
   - `/characters/{characterId}/sources`
   - 支持拖拽上传。
   - 支持粘贴文本。
   - 支持选择素材类型。

5. 生成进度页
   - `/characters/{characterId}/build`
   - 展示解析、抽取、生成、索引进度。

6. 聊天页
   - `/chat/{characterId}`
   - 支持文字聊天。
   - 后续支持语音输入和语音输出。

7. 记忆管理页
   - `/characters/{characterId}/memory`
   - 展示时间线、重要事件、共同地点、关系阶段。

8. 人设管理页
   - `/characters/{characterId}/persona`
   - 展示说话风格、情绪模式、禁用行为、硬规则。

9. 图谱可视化页
   - `/characters/{characterId}/graph`
   - 用 Cytoscape.js / React Flow 展示人物、地点、事件、情绪模式关系。

10. 版本历史页
    - `/characters/{characterId}/versions`
    - 支持回滚。

11. 数据与隐私页
    - `/settings/privacy`
    - 删除角色、导出数据、删除原始素材。

### 2.2 API 服务：Backend

建议技术栈：

- FastAPI
- Pydantic v2
- SQLAlchemy 2.0
- Alembic
- asyncpg
- arango-python
- Redis
- Celery / Dramatiq / RQ / Temporal

模块划分：

```text
backend/
  app/
    main.py
    core/
      config.py
      security.py
      logging.py
      rate_limit.py
    api/
      routes_auth.py
      routes_users.py
      routes_characters.py
      routes_sources.py
      routes_jobs.py
      routes_chat.py
      routes_memory.py
      routes_graph.py
      routes_versions.py
      routes_billing.py
      routes_admin.py
    db/
      postgres.py
      arango.py
      redis.py
    models/
      user.py
      character.py
      source.py
      memory.py
      persona.py
      conversation.py
      job.py
      billing.py
      audit.py
    schemas/
      auth.py
      character.py
      source.py
      chat.py
      graph.py
    services/
      auth_service.py
      character_service.py
      source_service.py
      parser_service.py
      embedding_service.py
      graph_service.py
      retrieval_service.py
      chat_service.py
      moderation_service.py
      version_service.py
    llm/
      client.py
      prompts/
        memory_analyzer.md
        persona_analyzer.md
        memory_builder.md
        persona_builder.md
        correction_handler.md
        chat_runtime.md
    workers/
      tasks.py
      ingest_tasks.py
      build_tasks.py
      graph_tasks.py
      embedding_tasks.py
```

### 2.3 Worker 服务

建议拆成逻辑队列：

1. ingest-worker
   - 下载对象存储文件。
   - 识别文件类型。
   - 抽取文本。
   - OCR。
   - 音频转写。

2. parser-worker
   - 微信记录解析。
   - QQ 记录解析。
   - 社交媒体截图解析。
   - 照片 EXIF 解析。
   - 图片、PDF、Office 文档转 Markdown：优先调用 mineru.net / MinerU API。
   - 本地 OCR 只作为 fallback，不作为 MVP 主路径。

3. analyzer-worker
   - 关系事件抽取。
   - 人格特征抽取。
   - 说话风格抽取。
   - 情绪模式抽取。
   - 冲突模式抽取。

4. embedding-worker
   - 对 memory chunks、source fragments、persona snippets 做 embedding。
   - 写入 ArangoDB vector index 对应集合。

5. graph-builder-worker
   - 从实体和事件构建 ArangoDB 图谱。
   - 生成节点和边。
   - 支持增量更新。

6. character-builder-worker
   - 生成最终 persona、memory、runtime prompt。
   - 创建新版本。
   - 标记角色 ready。

7. moderation-worker
   - 检查素材和生成结果中的高风险内容。

### 2.4 LLM 服务层

至少分 4 类模型调用：

1. Extractor Model
   - 用于结构化抽取。
   - 可以用便宜模型。
   - 输出 JSON。

2. Builder Model
   - 用于生成 persona/memory 文档。
   - 要求稳定、长上下文、结构化能力强。

3. Chat Model
   - 用于角色聊天。
   - 要求风格模仿能力强。

4. Moderation Model
   - 用于风控和安全分类。
   - 可以独立模型，也可以规则 + LLM 混合。

---

## 3. PostgreSQL Schema

### 3.1 扩展

```sql
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS citext;
```

### 3.2 用户与权限

```sql
CREATE TABLE users (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  email CITEXT UNIQUE,
  phone TEXT UNIQUE,
  password_hash TEXT,
  display_name TEXT,
  avatar_url TEXT,
  status TEXT NOT NULL DEFAULT 'active',
  plan TEXT NOT NULL DEFAULT 'free',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE user_oauth_accounts (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  provider TEXT NOT NULL,
  provider_user_id TEXT NOT NULL,
  access_token_encrypted TEXT,
  refresh_token_encrypted TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(provider, provider_user_id)
);
```

### 3.3 角色表

```sql
CREATE TABLE characters (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  slug TEXT NOT NULL,
  display_name TEXT NOT NULL,
  description TEXT,
  relationship_type TEXT,
  status TEXT NOT NULL DEFAULT 'draft',
  visibility TEXT NOT NULL DEFAULT 'private',
  current_version_id UUID,
  metadata JSONB NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(user_id, slug)
);

CREATE INDEX idx_characters_user_id ON characters(user_id);
CREATE INDEX idx_characters_status ON characters(status);
```

status 建议：

- draft
- uploading
- processing
- ready
- failed
- archived
- deleted

### 3.4 素材表

```sql
CREATE TABLE character_sources (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  character_id UUID NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
  user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  source_type TEXT NOT NULL,
  original_filename TEXT,
  object_key TEXT,
  mime_type TEXT,
  file_size BIGINT,
  checksum_sha256 TEXT,
  status TEXT NOT NULL DEFAULT 'uploaded',
  metadata JSONB NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_sources_character_id ON character_sources(character_id);
CREATE INDEX idx_sources_type ON character_sources(source_type);
```

source_type：

- wechat_export
- qq_export
- social_screenshot
- photo
- audio
- pdf
- text
- pasted_memory

### 3.5 原始片段和清洗片段

```sql
CREATE TABLE source_fragments (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  character_id UUID NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
  source_id UUID REFERENCES character_sources(id) ON DELETE SET NULL,
  fragment_index INTEGER NOT NULL,
  speaker TEXT,
  speaker_role TEXT,
  raw_text TEXT,
  clean_text TEXT NOT NULL,
  occurred_at TIMESTAMPTZ,
  metadata JSONB NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_fragments_character_id ON source_fragments(character_id);
CREATE INDEX idx_fragments_source_id ON source_fragments(source_id);
CREATE INDEX idx_fragments_occurred_at ON source_fragments(occurred_at);
```

speaker_role：

- user
- target
- third_party
- unknown

### 3.6 实体表

```sql
CREATE TABLE entities (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  character_id UUID NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
  entity_type TEXT NOT NULL,
  canonical_name TEXT NOT NULL,
  aliases JSONB NOT NULL DEFAULT '[]',
  confidence NUMERIC(4,3) NOT NULL DEFAULT 0.5,
  metadata JSONB NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(character_id, entity_type, canonical_name)
);

CREATE INDEX idx_entities_character_id ON entities(character_id);
CREATE INDEX idx_entities_type ON entities(entity_type);
```

entity_type：

- person
- place
- event
- date
- time_period
- object
- phrase
- emotion
- conflict_pattern
- speech_habit
- relationship_stage

### 3.7 记忆块元数据

向量本体不放 PostgreSQL；PostgreSQL 只保存 memory chunk 的业务元数据、版本、证据引用和 ArangoDB 文档引用。embedding 数组写入 ArangoDB 的 `memory_vectors` 集合，并在 ArangoDB 上建立 vector index。

```sql
CREATE TABLE memory_chunks (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  character_id UUID NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
  source_fragment_id UUID REFERENCES source_fragments(id) ON DELETE SET NULL,
  chunk_type TEXT NOT NULL,
  title TEXT,
  content TEXT NOT NULL,
  summary TEXT,
  arango_vector_key TEXT,
  embedding_model TEXT,
  embedding_dim INTEGER,
  embedding_status TEXT NOT NULL DEFAULT 'pending',
  salience_score NUMERIC(5,3) NOT NULL DEFAULT 0.5,
  confidence NUMERIC(4,3) NOT NULL DEFAULT 0.5,
  occurred_at TIMESTAMPTZ,
  time_range_start TIMESTAMPTZ,
  time_range_end TIMESTAMPTZ,
  emotion_tags JSONB NOT NULL DEFAULT '[]',
  entity_ids JSONB NOT NULL DEFAULT '[]',
  evidence_refs JSONB NOT NULL DEFAULT '[]',
  metadata JSONB NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_memory_chunks_character_id ON memory_chunks(character_id);
CREATE INDEX idx_memory_chunks_chunk_type ON memory_chunks(chunk_type);
CREATE INDEX idx_memory_chunks_salience ON memory_chunks(salience_score DESC);
CREATE INDEX idx_memory_chunks_occurred_at ON memory_chunks(occurred_at);
```

chunk_type：

- shared_experience
- conflict
- sweet_moment
- daily_habit
- inside_joke
- location_memory
- relationship_turning_point
- speech_example
- user_subjective_memory

### 3.8 Persona 表

```sql
CREATE TABLE character_personas (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  character_id UUID NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
  version INTEGER NOT NULL,
  layer0_hard_rules JSONB NOT NULL DEFAULT '[]',
  identity JSONB NOT NULL DEFAULT '{}',
  speaking_style JSONB NOT NULL DEFAULT '{}',
  emotional_patterns JSONB NOT NULL DEFAULT '{}',
  relationship_behavior JSONB NOT NULL DEFAULT '{}',
  markdown_content TEXT NOT NULL,
  evidence_refs JSONB NOT NULL DEFAULT '[]',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(character_id, version)
);

CREATE INDEX idx_personas_character_id ON character_personas(character_id);
```

### 3.9 关系记忆文档

```sql
CREATE TABLE character_memories (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  character_id UUID NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
  version INTEGER NOT NULL,
  timeline JSONB NOT NULL DEFAULT '[]',
  key_events JSONB NOT NULL DEFAULT '[]',
  places JSONB NOT NULL DEFAULT '[]',
  inside_jokes JSONB NOT NULL DEFAULT '[]',
  conflict_patterns JSONB NOT NULL DEFAULT '[]',
  sweet_moments JSONB NOT NULL DEFAULT '[]',
  markdown_content TEXT NOT NULL,
  evidence_refs JSONB NOT NULL DEFAULT '[]',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(character_id, version)
);
```

### 3.10 纠偏规则

```sql
CREATE TABLE character_corrections (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  character_id UUID NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
  user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  conversation_id UUID,
  original_assistant_message TEXT,
  user_feedback TEXT NOT NULL,
  correction_rule TEXT NOT NULL,
  rule_type TEXT NOT NULL,
  strength NUMERIC(4,3) NOT NULL DEFAULT 0.7,
  status TEXT NOT NULL DEFAULT 'active',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_corrections_character_id ON character_corrections(character_id);
```

rule_type：

- speaking_style
- emotional_response
- forbidden_behavior
- memory_fact
- relationship_boundary

### 3.11 版本表

```sql
CREATE TABLE character_versions (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  character_id UUID NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
  version INTEGER NOT NULL,
  persona_id UUID REFERENCES character_personas(id),
  memory_id UUID REFERENCES character_memories(id),
  runtime_prompt TEXT NOT NULL,
  change_summary TEXT,
  created_by TEXT NOT NULL DEFAULT 'system',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(character_id, version)
);

CREATE INDEX idx_versions_character_id ON character_versions(character_id);
```

### 3.12 会话与消息

```sql
CREATE TABLE conversations (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  character_id UUID NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
  title TEXT,
  status TEXT NOT NULL DEFAULT 'active',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE messages (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  user_id UUID REFERENCES users(id) ON DELETE SET NULL,
  character_id UUID REFERENCES characters(id) ON DELETE SET NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  model TEXT,
  token_input INTEGER,
  token_output INTEGER,
  retrieval_context JSONB NOT NULL DEFAULT '{}',
  safety_flags JSONB NOT NULL DEFAULT '[]',
  metadata JSONB NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_conversations_user_id ON conversations(user_id);
CREATE INDEX idx_conversations_character_id ON conversations(character_id);
CREATE INDEX idx_messages_conversation_id ON messages(conversation_id);
CREATE INDEX idx_messages_created_at ON messages(created_at);
```

### 3.13 任务表

```sql
CREATE TABLE jobs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id UUID REFERENCES users(id) ON DELETE CASCADE,
  character_id UUID REFERENCES characters(id) ON DELETE CASCADE,
  job_type TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  progress INTEGER NOT NULL DEFAULT 0,
  input JSONB NOT NULL DEFAULT '{}',
  output JSONB NOT NULL DEFAULT '{}',
  error TEXT,
  started_at TIMESTAMPTZ,
  finished_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_jobs_character_id ON jobs(character_id);
CREATE INDEX idx_jobs_status ON jobs(status);
CREATE INDEX idx_jobs_type ON jobs(job_type);
```

### 3.14 审计与风控

```sql
CREATE TABLE audit_logs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id UUID REFERENCES users(id) ON DELETE SET NULL,
  character_id UUID REFERENCES characters(id) ON DELETE SET NULL,
  action TEXT NOT NULL,
  ip_address INET,
  user_agent TEXT,
  metadata JSONB NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE moderation_events (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id UUID REFERENCES users(id) ON DELETE SET NULL,
  character_id UUID REFERENCES characters(id) ON DELETE SET NULL,
  object_type TEXT NOT NULL,
  object_id UUID,
  risk_type TEXT NOT NULL,
  severity TEXT NOT NULL,
  decision TEXT NOT NULL,
  details JSONB NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

---

## 4. ArangoDB 图谱 Schema

### 4.1 图谱设计原则

1. ArangoDB 节点必须能映射回 PostgreSQL。
2. 每个节点都要有：
   - character_id
   - source_pg_id
   - source_type
   - confidence
   - evidence_refs
3. 图谱只做关系推理、扩展召回、可视化。
4. 图谱不是主交易库。

### 4.2 Vertex Collections

建议节点集合：

```text
characters
persons
places
memory_events
time_periods
emotions
speech_habits
conflict_patterns
relationship_stages
objects
source_artifacts
memory_chunks
```

### 4.3 Edge Collections

建议边集合：

```text
knows
mentioned_in
happened_at
happened_during
triggered_by
responded_with
associated_with
recalls
part_of
changed_into
contradicts
supports
caused_emotion
uses_phrase
has_pattern
has_evidence
```

### 4.4 节点示例

#### memory_events

```json
{
  "_key": "event_2023_05_12_argument",
  "character_id": "uuid",
  "source_pg_id": "uuid-from-entities-or-memory-chunks",
  "title": "地铁站吵架",
  "event_type": "conflict",
  "occurred_at": "2023-05-12T20:30:00Z",
  "summary": "因为已读不回和临时取消见面发生争执。",
  "confidence": 0.82,
  "salience_score": 0.91,
  "evidence_refs": [
    {"source_fragment_id": "uuid", "quote": "算了不想吵"}
  ]
}
```

#### speech_habits

```json
{
  "_key": "habit_suanle_buxiangchao",
  "character_id": "uuid",
  "phrase": "算了不想吵",
  "habit_type": "conflict_closure",
  "tone": "avoidant",
  "confidence": 0.88,
  "examples": ["算了不想吵", "随便吧", "你非要这么想我也没办法"]
}
```

#### emotions

```json
{
  "_key": "emotion_avoidant_shutdown",
  "character_id": "uuid",
  "name": "回避型冷处理",
  "emotion_type": "avoidance",
  "description": "冲突升级时倾向于短句结束对话或消失。",
  "confidence": 0.76
}
```

### 4.5 向量集合与 Vector Index

向量库也使用 ArangoDB，不再使用 PostgreSQL/pgvector。建议单独建一个 `memory_vectors` document collection，用于语义召回；图谱中的 `memory_chunks` 节点可以通过 `memory_chunk_id` 或 `_key` 与它关联。

#### memory_vectors 文档示例

```json
{
  "_key": "vec_memory_chunk_uuid",
  "character_id": "uuid",
  "memory_chunk_id": "uuid",
  "source_fragment_id": "uuid",
  "title": "第一次去海边",
  "content": "毕业前第一次一起去海边，买了两瓶冰汽水。",
  "summary": "第一次海边约会记忆",
  "chunk_type": "shared_experience",
  "embedding": [0.012, -0.034, 0.056],
  "embedding_model": "text-embedding-model-name",
  "embedding_dim": 1536,
  "salience_score": 0.91,
  "confidence": 0.84,
  "emotion_tags": ["nostalgia", "sweet_moment"],
  "entity_ids": ["place_beach", "event_first_beach"],
  "evidence_refs": [
    {"source_fragment_id": "uuid", "quote": "那天海边风好大"}
  ],
  "status": "active",
  "created_at": "2026-04-29T00:00:00Z"
}
```

#### Vector Index 创建建议

ArangoDB Vector Index 要求：

- ArangoDB 3.12.4+ 引入；建议使用 3.12.9+。
- 服务启动参数启用 `--vector-index`。
- 一旦对部署启用，不能再关闭，因为会改变 RocksDB 存储结构。
- embedding 字段必须是固定维度的数字数组。
- vector index 训练不是完全增量式；大量新增数据后需要评估是否重建索引。

示例创建方式以实际驱动/API 为准，配置含义如下：

```json
{
  "type": "vector",
  "name": "idx_memory_vectors_embedding_cosine",
  "fields": ["embedding"],
  "sparse": true,
  "storedValues": [
    "character_id",
    "status",
    "chunk_type",
    "salience_score"
  ],
  "params": {
    "metric": "cosine",
    "dimension": 1536,
    "nLists": 100
  }
}
```

#### 向量召回 AQL

```aql
FOR doc IN memory_vectors
  FILTER doc.character_id == @character_id
  FILTER doc.status == "active"
  LET similarity = APPROX_NEAR_COSINE(doc.embedding, @query_embedding, { nProbe: 20 })
  SORT similarity DESC
  LIMIT 30
  RETURN MERGE(doc, { similarity })
```

#### 向量召回 + 图谱扩展 AQL

```aql
LET vector_matches = (
  FOR doc IN memory_vectors
    FILTER doc.character_id == @character_id
    FILTER doc.status == "active"
    LET similarity = APPROX_NEAR_COSINE(doc.embedding, @query_embedding, { nProbe: 20 })
    SORT similarity DESC
    LIMIT 20
    RETURN MERGE(doc, { similarity })
)

FOR match IN vector_matches
  LET related = (
    FOR v, e, p IN 1..2 ANY CONCAT("memory_chunks/", match.memory_chunk_id) GRAPH "character_graph"
      FILTER v.character_id == @character_id
      LIMIT 20
      RETURN { vertex: v, edge: e, path: p }
  )
  RETURN { match, related }
```

### 4.5 边示例

```json
{
  "_from": "memory_events/event_2023_05_12_argument",
  "_to": "places/place_subway_station",
  "relation": "HAPPENED_AT",
  "confidence": 0.7,
  "evidence_refs": []
}
```

```json
{
  "_from": "memory_events/event_2023_05_12_argument",
  "_to": "speech_habits/habit_suanle_buxiangchao",
  "relation": "RESPONDED_WITH",
  "confidence": 0.9,
  "evidence_refs": [
    {"message_id": "uuid", "quote": "算了不想吵"}
  ]
}
```

```json
{
  "_from": "memory_events/event_2023_05_12_argument",
  "_to": "emotions/emotion_avoidant_shutdown",
  "relation": "ASSOCIATED_WITH",
  "confidence": 0.83
}
```

### 4.6 图查询示例

查找和“海边”相关的两跳记忆：

```aql
FOR place IN places
  FILTER place.character_id == @character_id
  FILTER CONTAINS(place.name, @place_name)
  FOR v, e, p IN 1..2 ANY place GRAPH 'character_graph'
    FILTER v.character_id == @character_id
    RETURN DISTINCT {
      vertex: v,
      path: p
    }
```

查找某个事件关联的口头禅和情绪模式：

```aql
FOR event IN memory_events
  FILTER event._key == @event_key
  FOR v, e IN 1..2 OUTBOUND event GRAPH 'character_graph'
    FILTER IS_SAME_COLLECTION('speech_habits', v) OR IS_SAME_COLLECTION('emotions', v)
    RETURN { node: v, edge: e }
```

---

## 5. 联合检索流程

### 5.1 目标

每次聊天时，不要把全部聊天记录塞进模型，而是做“向量召回 + 图谱扩展 + 重排 + Prompt 拼装”。

### 5.2 在线聊天检索流程

输入：

```text
用户：你还记得我们第一次去海边吗？
```

步骤：

1. 用户消息预处理
   - 语言检测
   - 敏感内容检测
   - 当前意图识别：回忆、闲聊、争吵、复合暗示、情绪宣泄等

2. Query Embedding
   - 对用户消息生成 embedding。

3. ArangoDB 向量召回

```aql
FOR doc IN memory_vectors
  FILTER doc.character_id == @character_id
  FILTER doc.status == "active"
  LET similarity = APPROX_NEAR_COSINE(doc.embedding, @query_embedding, { nProbe: 20 })
  SORT similarity DESC
  LIMIT 30
  RETURN {
    memory_chunk_id: doc.memory_chunk_id,
    title: doc.title,
    content: doc.content,
    summary: doc.summary,
    chunk_type: doc.chunk_type,
    salience_score: doc.salience_score,
    emotion_tags: doc.emotion_tags,
    entity_ids: doc.entity_ids,
    evidence_refs: doc.evidence_refs,
    similarity: similarity
  }
```

说明：ArangoDB vector search 需要在 `memory_vectors.embedding` 上创建 vector index；AQL 里必须使用 `SORT APPROX_NEAR_COSINE(...) DESC` 和 `LIMIT` 才能走向量索引。ArangoDB 3.12.6+ 支持在 `FOR` 和 `SORT` 之间使用 `FILTER` 做预过滤。

4. 实体抽取
   - 从用户输入中识别：
     - 地点：海边
     - 时间：第一次
     - 主体：我们
     - 意图：回忆确认

5. ArangoDB 图谱扩展
   - 从 Place(海边) 找相关事件。
   - 从“第一次”倾向找时间线靠前事件。
   - 从相关事件扩展到：
     - speech_habits
     - emotion patterns
     - source artifacts
     - relationship stages

6. 候选合并
   - 合并向量召回结果和图谱扩展结果。

7. 重排评分

推荐 scoring：

```text
score =
  0.40 * vector_similarity
+ 0.20 * graph_relevance
+ 0.15 * salience_score
+ 0.10 * recency_or_timeline_match
+ 0.10 * emotion_match
+ 0.05 * evidence_confidence
```

8. 构建 Prompt Context

结构：

```text
[Layer 0 Hard Rules]
- 不要说出现实中的 ta 绝不可能说的话，除非证据支持。
- 不主动承诺现实联系。
- 不鼓励骚扰、跟踪或执念。

[Persona]
- 说话风格：短句，嘴硬，冲突时回避。
- 常用语："算了"、"随便吧"、"你又来了"。
- 情绪模式：被追问时容易冷处理。

[Relevant Memories]
1. 第一次去海边是在毕业前，天气很热，两个人买了冰汽水。
2. 当时 ta 说过："以后要是分开了你肯定还会记得这天。"

[Correction Rules]
- ta 不会突然长篇大论。
- ta 不会主动说“我也想你”。

[Recent Conversation]
...

[User Message]
你还记得我们第一次去海边吗？
```

9. 生成回复

10. 后处理
   - 长度控制。
   - 风格一致性检查。
   - 风控检查。
   - 可选 TTS。

### 5.3 运行时 Prompt 模板

```text
你正在模拟一个基于用户记忆和材料生成的角色。
你的目标不是讨好用户，而是根据 Persona 和 Relationship Memory，生成这个角色更可能说出的话。

必须遵守：
1. 不要编造没有证据的重大关系变化。
2. 不要突然表白、道歉、复合，除非证据支持。
3. 不要鼓励用户现实骚扰、跟踪、联系真实人物。
4. 如果用户明显沉迷、自伤或失控，温和引导其寻求现实支持。
5. 输出要符合角色说话习惯，不要像心理咨询师，除非角色本来如此。

角色 Persona：
{{persona}}

关系记忆：
{{relevant_memory}}

纠偏规则：
{{corrections}}

最近对话：
{{recent_messages}}

用户消息：
{{user_message}}

请用角色本人可能的语气回复。
```

---

## 6. 角色生成流水线

### 6.1 创建角色流程

```text
用户创建角色
  -> 填基础信息
  -> 上传素材
  -> 创建 build_character job
  -> 后台异步处理
  -> 生成 persona/memory/version
  -> 角色状态变为 ready
```

### 6.2 详细流水线

#### Step 1：Basic Intake

用户填写：

- 角色代号
- 关系类型
- 在一起多久/认识多久
- 分开多久
- 基础描述
- MBTI/星座/标签，可选
- 用户主观印象

写入：

- characters
- character_sources，其中 source_type = pasted_memory

#### Step 2：Source Ingestion

对不同素材使用不同 parser。

微信：

```text
wechat_export -> wechat_parser -> source_fragments
```

QQ：

```text
qq_export -> qq_parser -> source_fragments
```

图片：

```text
image -> mineru.net / MinerU API -> markdown/json -> source_fragments + source metadata
```

PDF / Office 文档：

```text
pdf/docx/pptx/xlsx -> mineru.net / MinerU API -> markdown/json -> source_fragments + source metadata
```

本地 OCR fallback：

```text
image/pdf -> local OCR pipeline -> markdown/text -> source_fragments
```

说明：MVP 主路径不自建 OCR 推理服务，避免 CPU/GPU 运维复杂度；本地 OCR 只用于 mineru.net 不可用、用户选择私有化处理或企业部署场景。

语音：

```text
audio -> STT -> source_fragments
```

#### Step 3：Chunking

把 source_fragments 切成 memory_chunks：

- 按时间窗口
- 按话题
- 按事件边界
- 按争吵/和好/约会等模式

#### Step 4：Entity Extraction

抽取实体：

- person
- place
- event
- time period
- phrase
- emotion
- object
- relationship stage

写入：

- entities
- memory_chunks.entity_ids

#### Step 5：Memory Analysis

输入：

- 清洗后的聊天片段
- 用户口述
- 图片/OCR/EXIF 结果

输出：

- timeline
- key_events
- places
- inside_jokes
- conflict_patterns
- sweet_moments

写入：

- character_memories
- memory_chunks

#### Step 6：Persona Analysis

抽取：

- Layer 0 hard rules
- identity
- speaking_style
- emotional_patterns
- relationship_behavior
- forbidden behaviors
- supported behaviors

写入：

- character_personas

#### Step 7：Embedding

对这些内容生成 embedding：

- memory_chunks.content
- source_fragments.clean_text
- persona speaking examples

写入：

- memory_chunks.embedding

#### Step 8：Graph Build

从 PostgreSQL 派生 ArangoDB：

- entities -> vertices
- memory_chunks/events -> vertices
- evidence/entity relationship -> edges

#### Step 9：Runtime Prompt Build

合并：

- persona markdown
- memory markdown
- correction rules
- safety rules

写入：

- character_versions.runtime_prompt
- characters.current_version_id

#### Step 10：Moderation Review

检查：

- 是否涉及未成年人
- 是否包含强隐私泄露
- 是否鼓励骚扰
- 是否包含自伤风险
- 是否包含未经授权的真人语音克隆

通过后：

- characters.status = ready

失败：

- characters.status = failed 或 needs_review


### 6.5 MinerU 文档解析 API 集成方案

平台的图片、PDF、Office 文档转 Markdown 统一走 MinerU。MinerU 分两种接口：

| 模式 | 接口 | Token | 限制 | 输出 | 推荐用途 |
|---|---|---|---|---|---|
| 精准解析 API | `/api/v4/extract/task`、`/api/v4/file-urls/batch`、`/api/v4/extract/task/batch` | 需要 | ≤ 200MB，≤ 200 页，支持批量 | zip，内含 Markdown、JSON，可额外导出 docx/html/latex | 正式用户、复杂文档、付费任务、批量任务 |
| Agent 轻量解析 API | `/api/v1/agent/parse/url`、`/api/v1/agent/parse/file` | 不需要，IP 限频 | ≤ 10MB，≤ 20 页，单文件 | Markdown CDN 链接 | MVP、Agent 工作流、快速预览、小文件 |

#### 6.5.1 平台默认路由策略

建议不要让用户直接选择 MinerU 接口，而是在后端自动路由：

1. 小文件、轻量预览：
   - 文件大小 ≤ 10MB
   - 页数 ≤ 20 页，或用户只选了 `page_range` 的小范围
   - 不需要复杂表格/公式高精度
   - 使用 Agent 轻量解析 API

2. 正式生成角色素材：
   - 默认使用精准解析 API
   - 模型版本优先 `vlm`
   - 开启表格和公式识别
   - 输出 Markdown + JSON

3. 大文件或批量导入：
   - 文件大小 > 10MB 或页数 > 20 页
   - 多文件上传
   - 使用精准解析 API 的 batch 模式

4. HTML 文件：
   - 使用精准解析 API
   - `model_version = MinerU-HTML`

5. Agent API 返回轻量限制错误时自动升级：
   - `-30001` 文件超过 10MB：切到精准 API
   - `-30003` 页数超限：切到精准 API，或提示用户设置页码范围
   - `-30002` 文件类型不支持：提示用户换格式，或走精准 API 支持范围检查

#### 6.5.2 新增配置项

```text
MINERU_API_BASE=https://mineru.net
MINERU_API_TOKEN=***
MINERU_DEFAULT_MODE=precise
MINERU_DEFAULT_MODEL_VERSION=vlm
MINERU_AGENT_MAX_FILE_SIZE_MB=10
MINERU_AGENT_MAX_PAGES=20
MINERU_PRECISE_MAX_FILE_SIZE_MB=200
MINERU_PRECISE_MAX_PAGES=200
MINERU_POLL_INTERVAL_SECONDS=3
MINERU_POLL_TIMEOUT_SECONDS=600
MINERU_CALLBACK_BASE_URL=https://api.example.com
MINERU_CALLBACK_SEED=...
SILICONFLOW_API_BASE=https://api.siliconflow.cn/v1
SILICONFLOW_API_KEY=...
SILICONFLOW_CHAT_MODEL=Pro/zai-org/GLM-4.7
SILICONFLOW_EXTRACTOR_MODEL=Pro/zai-org/GLM-4.7
SILICONFLOW_EMBEDDING_MODEL=Qwen/Qwen3-Embedding-8B
SILICONFLOW_EMBEDDING_DIMENSIONS=1024
SILICONFLOW_RERANK_MODEL=BAAI/bge-reranker-v2-m3
```

说明：

- `MINERU_API_TOKEN` 只用于精准解析 API。
- Agent 轻量解析 API 不需要 Authorization。
- 如果生产环境有公网回调地址，优先使用 callback；否则使用轮询。

#### 6.5.3 数据库字段补充

`character_sources.metadata` 中保存 MinerU 任务信息：

```json
{
  "mineru": {
    "mode": "agent | precise | precise_batch",
    "task_id": "uuid",
    "batch_id": "uuid",
    "data_id": "source_uuid_or_business_key",
    "state": "pending | running | done | failed",
    "model_version": "pipeline | vlm | MinerU-HTML",
    "markdown_url": "https://cdn-mineru.../full.md",
    "full_zip_url": "https://cdn-mineru.../result.zip",
    "err_code": null,
    "err_msg": null,
    "trace_id": "...",
    "submitted_at": "...",
    "finished_at": "..."
  }
}
```

建议新增独立表 `document_parse_jobs`，避免所有状态都塞进 JSON：

```sql
CREATE TABLE document_parse_jobs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  character_id UUID NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
  source_id UUID NOT NULL REFERENCES character_sources(id) ON DELETE CASCADE,
  provider TEXT NOT NULL DEFAULT 'mineru',
  mode TEXT NOT NULL,
  model_version TEXT,
  mineru_task_id TEXT,
  mineru_batch_id TEXT,
  data_id TEXT,
  state TEXT NOT NULL DEFAULT 'created',
  markdown_url TEXT,
  full_zip_url TEXT,
  markdown_object_key TEXT,
  result_zip_object_key TEXT,
  err_code TEXT,
  err_msg TEXT,
  trace_id TEXT,
  request_payload JSONB NOT NULL DEFAULT '{}',
  response_payload JSONB NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at TIMESTAMPTZ
);

CREATE INDEX idx_document_parse_jobs_source_id ON document_parse_jobs(source_id);
CREATE INDEX idx_document_parse_jobs_state ON document_parse_jobs(state);
CREATE INDEX idx_document_parse_jobs_mineru_task_id ON document_parse_jobs(mineru_task_id);
CREATE INDEX idx_document_parse_jobs_mineru_batch_id ON document_parse_jobs(mineru_batch_id);
```

#### 6.5.4 精准解析 API：单 URL 任务

适用：文件已经在对象存储中，并且后端能生成 MinerU 可访问的 HTTPS URL。

请求：

```http
POST https://mineru.net/api/v4/extract/task
Authorization: Bearer <MINER...KEN>
Content-Type: application/json
```

请求体：

```json
{
  "url": "https://cdn.example.com/source.pdf",
  "model_version": "vlm",
  "is_ocr": false,
  "enable_formula": true,
  "enable_table": true,
  "language": "ch",
  "data_id": "source_uuid",
  "extra_formats": ["html"],
  "page_ranges": "1-200",
  "no_cache": false,
  "cache_tolerance": 900
}
```

返回：

```json
{
  "code": 0,
  "data": {
    "task_id": "a90e6ab6-44f3-4554-b459-b62fe4c6b436"
  },
  "msg": "ok",
  "trace_id": "..."
}
```

轮询：

```http
GET https://mineru.net/api/v4/extract/task/{task_id}
Authorization: Bearer <MINER...KEN>
```

完成后读取：

- `data.full_zip_url`
- zip 中的 `full.md`
- zip 中的结构化 JSON，如 content_list / middle / model 结果

平台处理：

1. 下载 `full_zip_url`。
2. 保存原始 zip 到对象存储。
3. 解压提取 `full.md`。
4. 保存 Markdown 到对象存储。
5. Markdown 分段写入 `source_fragments`。
6. JSON 结果可进入后续实体/表格/图片抽取。

#### 6.5.5 精准解析 API：本地文件批量上传

适用：用户直接上传本地文件到平台，平台希望交给 MinerU 批量解析。

流程：

```text
POST /api/v4/file-urls/batch
  -> 返回 batch_id + file_urls
  -> 后端或客户端 PUT 文件到 file_urls
  -> MinerU 自动提交解析任务
  -> GET /api/v4/extract-results/batch/{batch_id}
  -> 下载 full_zip_url
```

请求：

```json
{
  "files": [
    {"name": "demo.pdf", "data_id": "source_uuid_1"},
    {"name": "chat_screenshot.png", "data_id": "source_uuid_2"}
  ],
  "model_version": "vlm",
  "enable_formula": true,
  "enable_table": true,
  "language": "ch"
}
```

限制：

- 单次申请上传链接 ≤ 50 个。
- 上传 URL 有效期 24 小时。
- 文件大小 ≤ 200MB。
- 页数 ≤ 200 页。

#### 6.5.6 精准解析 API：URL 批量任务

适用：平台已经把文件上传到自己的对象存储，并能生成公开或签名 URL。

接口：

```http
POST https://mineru.net/api/v4/extract/task/batch
```

请求：

```json
{
  "files": [
    {"url": "https://cdn.example.com/a.pdf", "data_id": "source_uuid_1"},
    {"url": "https://cdn.example.com/b.png", "data_id": "source_uuid_2"}
  ],
  "model_version": "vlm",
  "enable_formula": true,
  "enable_table": true,
  "language": "ch"
}
```

结果查询：

```http
GET https://mineru.net/api/v4/extract-results/batch/{batch_id}
```

#### 6.5.7 Agent 轻量解析 API：URL 模式

适用：小文件、快速预览、无 Token 环境。

请求：

```http
POST https://mineru.net/api/v1/agent/parse/url
Content-Type: application/json
```

请求体：

```json
{
  "url": "https://cdn.example.com/demo.pdf",
  "file_name": "demo.pdf",
  "language": "ch",
  "page_range": "1-10",
  "enable_table": true,
  "is_ocr": false,
  "enable_formula": true
}
```

查询：

```http
GET https://mineru.net/api/v1/agent/parse/{task_id}
```

完成后返回：

```json
{
  "code": 0,
  "data": {
    "task_id": "...",
    "state": "done",
    "markdown_url": "https://cdn-mineru.../full.md"
  },
  "msg": "ok"
}
```

平台处理：

1. 下载 `markdown_url`。
2. 保存 Markdown 到对象存储。
3. 分段写入 `source_fragments`。

#### 6.5.8 Agent 轻量解析 API：文件上传模式

适用：小文件直接上传到 MinerU 签名 OSS URL。

流程：

```text
POST /api/v1/agent/parse/file
  -> 返回 task_id + file_url
  -> PUT 文件到 file_url
  -> GET /api/v1/agent/parse/{task_id}
  -> 获取 markdown_url
```

请求：

```json
{
  "file_name": "document.pdf",
  "language": "ch",
  "page_range": "1-10",
  "enable_table": true,
  "is_ocr": false,
  "enable_formula": true
}
```

限制：

- 无需 Token。
- IP 限频。
- 文件大小 ≤ 10MB。
- 页数 ≤ 20 页。
- 单文件，不支持批量。
- 仅输出 Markdown。

#### 6.5.9 回调 vs 轮询

精准 API 支持 callback。生产建议：

1. 后端有稳定公网地址时，使用 callback。
2. callback URL：

```text
POST /api/integrations/mineru/callback
```

3. 请求中包含 `checksum` 和 `content`。
4. 使用 `uid + seed + content` 做 SHA256 校验。
5. 校验成功后更新 `document_parse_jobs`。
6. callback 失败 MinerU 最多重推 5 次。

MVP 可以先用轮询：

```text
提交任务 -> document_parse_jobs.state=pending -> worker 每 3 秒查一次 -> done 后下载结果
```

#### 6.5.10 错误处理策略

精准 API 常见错误：

| 错误码 | 含义 | 平台策略 |
|---|---|---|
| A0202 | Token 错误 | 标记系统配置错误，告警 |
| A0211 | Token 过期 | 标记系统配置错误，告警 |
| -60005 | 文件大小超限 | 提示用户拆分文件 |
| -60006 | 页数超限 | 提示用户设置 page_ranges 或拆分 |
| -60007 | 模型服务不可用 | 指数退避重试 |
| -60008 | 文件读取超时 | 检查 URL 可访问性，重试 |
| -60009 | 队列满 | 延迟重试 |
| -60015 / -60016 | 文件转换失败 | 提示用户转 PDF 后重试 |
| -60018 | 每日任务上限 | 降级到 Agent API 或提示稍后重试 |

Agent API 常见错误：

| 错误码 | 含义 | 平台策略 |
|---|---|---|
| -30001 | 文件超过 10MB | 自动切到精准 API |
| -30002 | 文件类型不支持 | 提示换格式或精准 API 复查 |
| -30003 | 页数超限 | 自动切到精准 API，或要求 page_range |
| -30004 | 请求参数错误 | 记录 bug，返回用户友好错误 |
| HTTP 429 | IP 限频 | 退避重试，必要时切到精准 API |

#### 6.5.11 推荐实现接口封装

后端建议封装一个 `MinerUClient`：

```python
class MinerUClient:
    def submit_agent_url(self, url: str, file_name: str | None = None, **options) -> dict: ...
    def submit_agent_file(self, file_name: str, **options) -> dict: ...
    def get_agent_result(self, task_id: str) -> dict: ...

    def submit_precise_url(self, url: str, data_id: str, **options) -> dict: ...
    def submit_precise_url_batch(self, files: list[dict], **options) -> dict: ...
    def create_precise_upload_urls(self, files: list[dict], **options) -> dict: ...
    def get_precise_task(self, task_id: str) -> dict: ...
    def get_precise_batch(self, batch_id: str) -> dict: ...

    def download_markdown(self, markdown_url: str) -> str: ...
    def download_and_extract_zip(self, full_zip_url: str) -> dict: ...
```

上层业务不要直接调用 requests，而是只调用：

```python
DocumentParseService.submit(source_id)
DocumentParseService.poll(job_id)
DocumentParseService.ingest_result(job_id)
```

#### 6.5.12 对本项目的最终建议

MVP 默认策略：

1. 用户粘贴文本：不走 MinerU。
2. txt / csv / mht 聊天记录：本地 parser。
3. 图片 / PDF / DOCX / PPTX / XLSX：优先 MinerU。
4. 小文件快速解析：Agent 轻量 API。
5. 正式构建角色：精准 API，`model_version=vlm`。
6. HTML：精准 API，`model_version=MinerU-HTML`。
7. MinerU 输出 Markdown 后，统一进入 source_fragments 和后续 memory/persona 流水线。



### 6.6 SiliconFlow 模型、Embedding 与 Rerank 集成方案

平台第一阶段模型服务统一接入硅基流动 SiliconFlow，用于：

1. Chat / 角色回复生成。
2. Persona / Memory / Correction 抽取与生成。
3. Embedding 生成，并写入 ArangoDB Vector Index。
4. Rerank 重排序，用于向量召回与图谱扩展后的候选记忆排序。

#### 6.6.1 基础配置

```text
SILICONFLOW_API_BASE=https://api.siliconflow.cn/v1
SILICONFLOW_API_KEY=...
SILICONFLOW_CHAT_MODEL=Pro/zai-org/GLM-4.7
SILICONFLOW_EXTRACTOR_MODEL=Pro/zai-org/GLM-4.7
SILICONFLOW_EMBEDDING_MODEL=Qwen/Qwen3-Embedding-8B
SILICONFLOW_EMBEDDING_DIMENSIONS=1024
SILICONFLOW_RERANK_MODEL=BAAI/bge-reranker-v2-m3
SILICONFLOW_RERANK_TOP_N=10
SILICONFLOW_TIMEOUT_SECONDS=120
SILICONFLOW_MAX_RETRIES=3
```

说明：

- Chat Completions 使用 OpenAI 风格接口：`POST /chat/completions`。
- Embeddings 使用：`POST /embeddings`。
- Rerank 使用：`POST /rerank`。
- 所有接口统一使用：`Authorization: Bearer <SILICONFLOW_API_KEY>`。
- 模型名需要允许配置，避免后续模型上下线导致代码改动。

#### 6.6.2 推荐模型分工

| 场景 | 推荐模型类型 | 默认建议 |
|---|---|---|
| 在线角色聊天 | Chat LLM | `Pro/zai-org/GLM-4.7` 或同级中文强模型 |
| 角色生成/抽取 | Chat LLM | 稳定、JSON 能力强、长上下文模型 |
| 记忆摘要/纠偏规则 | Chat LLM | 成本较低但结构化稳定的模型 |
| Embedding | Embedding | `Qwen/Qwen3-Embedding-8B`，可指定 dimensions |
| 低成本 Embedding | Embedding | `BAAI/bge-m3` 或 `Pro/BAAI/bge-m3` |
| Rerank | Reranker | `BAAI/bge-reranker-v2-m3` |
| Qwen Rerank | Reranker | `Qwen/Qwen3-Reranker-8B`，支持 instruction |

Embedding 模型输入限制需要在 chunking 阶段考虑：

| 模型 | 最大输入 Token |
|---|---:|
| `BAAI/bge-large-zh-v1.5` | 512 |
| `BAAI/bge-large-en-v1.5` | 512 |
| `netease-youdao/bce-embedding-base_v1` | 512 |
| `BAAI/bge-m3` | 8192 |
| `Pro/BAAI/bge-m3` | 8192 |
| `Qwen/Qwen3-Embedding-8B` | 32768 |
| `Qwen/Qwen3-Embedding-4B` | 32768 |
| `Qwen/Qwen3-Embedding-0.6B` | 32768 |

Qwen3 Embedding 支持自定义维度：

- `Qwen/Qwen3-Embedding-8B`: 64、128、256、512、768、1024、1536、2048、2560、4096
- `Qwen/Qwen3-Embedding-4B`: 64、128、256、512、768、1024、1536、2048、2560
- `Qwen/Qwen3-Embedding-0.6B`: 64、128、256、512、768、1024

本项目建议 MVP 使用：

```text
SILICONFLOW_EMBEDDING_MODEL=Qwen/Qwen3-Embedding-8B
SILICONFLOW_EMBEDDING_DIMENSIONS=1024
```

理由：

- 中文和长文本能力更适合聊天记录/关系记忆。
- 1024 维在效果、存储、ArangoDB vector index 成本之间比较均衡。
- 后续可升到 1536/2048，但要重建 ArangoDB vector index 和全部 embedding。

#### 6.6.3 Chat Completions 接口

Endpoint：

```http
POST https://api.siliconflow.cn/v1/chat/completions
Authorization: Bearer <SILICONFLOW_API_KEY>
Content-Type: application/json
```

请求示例：

```json
{
  "model": "Pro/zai-org/GLM-4.7",
  "messages": [
    {"role": "system", "content": "你是一个严格按照 Persona 和 Memory 说话的角色模拟引擎。"},
    {"role": "user", "content": "你还记得我们第一次去海边吗？"}
  ],
  "temperature": 0.7,
  "top_p": 0.7,
  "max_tokens": 1024,
  "stream": false,
  "enable_thinking": false
}
```

在线聊天建议：

- 普通角色回复：`enable_thinking=false`，降低延迟和成本。
- 复杂分析任务，如 persona 生成、冲突模式总结：可按模型支持情况启用 `enable_thinking=true`。
- `max_tokens` 不要顶满上下文窗口，预留系统开销。
- 网页聊天建议支持 `stream=true`，后端用 SSE 转发给前端。

#### 6.6.4 Embeddings 接口

Endpoint：

```http
POST https://api.siliconflow.cn/v1/embeddings
Authorization: Bearer <SILICONFLOW_API_KEY>
Content-Type: application/json
```

单条请求：

```json
{
  "model": "Qwen/Qwen3-Embedding-8B",
  "input": "毕业前第一次一起去海边，买了两瓶冰汽水。",
  "encoding_format": "float",
  "dimensions": 1024
}
```

批量请求：

```json
{
  "model": "Qwen/Qwen3-Embedding-8B",
  "input": [
    "第一次去海边的记忆。",
    "地铁站吵架后，对方说算了不想吵。"
  ],
  "encoding_format": "float",
  "dimensions": 1024
}
```

返回中的 `data[*].embedding` 写入 ArangoDB `memory_vectors.embedding`。

注意：

- ArangoDB vector index 的 dimension 必须和 SiliconFlow embedding dimensions 一致。
- 如果更换 embedding 模型或维度，需要新建索引并重算全部向量。
- `memory_chunks.embedding_dim` 与 `memory_vectors.embedding_dim` 都要保存当前维度。
- 对于不同角色可共用同一个 embedding 模型；不建议同一集合混用不同维度。

#### 6.6.5 Rerank 接口

Endpoint：

```http
POST https://api.siliconflow.cn/v1/rerank
Authorization: Bearer <SILICONFLOW_API_KEY>
Content-Type: application/json
```

请求示例：

```json
{
  "model": "BAAI/bge-reranker-v2-m3",
  "query": "你还记得我们第一次去海边吗？",
  "documents": [
    "毕业前第一次一起去海边，买了两瓶冰汽水。",
    "地铁站吵架后，对方说算了不想吵。",
    "生日那天忘记发消息，第二天假装没发生。"
  ],
  "top_n": 2,
  "return_documents": false,
  "max_chunks_per_doc": 1,
  "overlap_tokens": 40
}
```

返回示例：

```json
{
  "id": "...",
  "results": [
    {"index": 0, "relevance_score": 0.93},
    {"index": 2, "relevance_score": 0.41}
  ],
  "meta": [
    {"tokens": {"input_tokens": 123, "output_tokens": 0}}
  ]
}
```

注意：

- `documents` 当前主要传字符串数组。
- 返回的 `index` 对应输入 documents 的下标。
- `return_documents=false` 可以减少响应体大小。
- `max_chunks_per_doc` 和 `overlap_tokens` 仅部分模型支持，如 `BAAI/bge-reranker-v2-m3`、`Pro/BAAI/bge-reranker-v2-m3`、`netease-youdao/bce-reranker-base_v1`。
- `overlap_tokens` 最大为 80。

#### 6.6.6 检索链路中 SiliconFlow 的位置

最终聊天检索链路调整为：

```text
用户消息
  -> SiliconFlow Embedding 生成 query vector
  -> ArangoDB memory_vectors 向量召回 top 30-80
  -> ArangoDB Graph 扩展相关事件/地点/情绪/口头禅
  -> 合并候选 memory chunks
  -> SiliconFlow Rerank 对候选文本重排 top 8-15
  -> 拼接 Persona + Memory + Corrections + Recent Messages
  -> SiliconFlow Chat Completions 生成回复
  -> 风控后处理
  -> 保存 messages
```

重排前候选建议：

- 向量召回：30 条。
- 图谱扩展：每条向量结果 1-2 跳，最多补充 30 条。
- 合并去重后：最多 60 条。
- Rerank 输入：控制在 20-40 条，避免成本过高。
- Rerank 输出：top 8-15 条进入 prompt。

#### 6.6.7 Rerank 打分融合

SiliconFlow Rerank 之后，建议最终分数融合：

```text
final_score =
  0.50 * rerank_score
+ 0.20 * vector_similarity
+ 0.15 * graph_relevance
+ 0.10 * salience_score
+ 0.05 * evidence_confidence
```

如果 rerank 服务不可用，降级为：

```text
fallback_score =
  0.45 * vector_similarity
+ 0.25 * graph_relevance
+ 0.20 * salience_score
+ 0.10 * evidence_confidence
```

#### 6.6.8 新增表：model_invocations

建议记录所有模型调用，方便成本统计、追踪和排错：

```sql
CREATE TABLE model_invocations (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id UUID REFERENCES users(id) ON DELETE SET NULL,
  character_id UUID REFERENCES characters(id) ON DELETE SET NULL,
  provider TEXT NOT NULL DEFAULT 'siliconflow',
  endpoint TEXT NOT NULL,
  model TEXT NOT NULL,
  purpose TEXT NOT NULL,
  request_id TEXT,
  trace_id TEXT,
  input_tokens INTEGER,
  output_tokens INTEGER,
  total_tokens INTEGER,
  latency_ms INTEGER,
  status TEXT NOT NULL,
  error_code TEXT,
  error_message TEXT,
  metadata JSONB NOT NULL DEFAULT '{}',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_model_invocations_user_id ON model_invocations(user_id);
CREATE INDEX idx_model_invocations_character_id ON model_invocations(character_id);
CREATE INDEX idx_model_invocations_provider ON model_invocations(provider);
CREATE INDEX idx_model_invocations_purpose ON model_invocations(purpose);
CREATE INDEX idx_model_invocations_created_at ON model_invocations(created_at);
```

purpose 建议：

- chat_reply
- persona_analysis
- memory_analysis
- correction_rule
- embedding_chunk
- embedding_query
- rerank_memory
- moderation

#### 6.6.9 后端封装建议

建议封装 `SiliconFlowClient`：

```python
class SiliconFlowClient:
    def chat_completion(self, messages: list[dict], model: str, **options) -> dict: ...
    def stream_chat_completion(self, messages: list[dict], model: str, **options): ...
    def create_embeddings(self, inputs: list[str] | str, model: str, dimensions: int | None = None) -> dict: ...
    def rerank(self, query: str, documents: list[str], model: str, top_n: int | None = None, **options) -> dict: ...
```

业务层再封装：

```python
EmbeddingService.embed_memory_chunks(character_id, chunk_ids)
RetrievalService.retrieve_and_rerank(character_id, user_message)
ChatService.generate_reply(conversation_id, user_message)
CharacterBuildService.generate_persona_and_memory(character_id)
```

#### 6.6.10 失败降级策略

1. Chat 失败：
   - 重试 2-3 次。
   - 仍失败则返回“当前模型服务繁忙”。

2. Embedding 失败：
   - job 状态保持 retryable_failed。
   - 不写入 ArangoDB vector。
   - 后台重试。

3. Rerank 失败：
   - 不阻断聊天。
   - 使用向量相似度 + 图谱分数 fallback。

4. 模型下线：
   - 所有模型名来自配置。
   - 后台健康检查模型可用性。
   - 管理后台支持热切模型。

#### 6.6.11 对本项目的最终建议

第一版模型配置建议：

```text
Chat:      Pro/zai-org/GLM-4.7 或你在硅基流动上实测最稳的中文模型
Extractor: 同 Chat，或更便宜的结构化输出模型
Embedding: Qwen/Qwen3-Embedding-8B，dimensions=1024
Rerank:    BAAI/bge-reranker-v2-m3
```

后续优化：

- 如果 embedding 成本高，评估 `BAAI/bge-m3`。
- 如果 rerank 候选很多，先用图谱/metadata 缩小到 20-40 条再调用 rerank。
- 如果角色聊天风格不稳定，单独为 chat_reply 和 persona_analysis 使用不同模型。


### 6.3 增量更新流程

用户追加聊天记录或说“我想起来了”：

```text
新素材 -> parser -> 新 fragments -> 新 chunks -> 增量 analysis -> merge persona/memory -> 新版本 -> graph 增量更新
```

不要覆盖旧版本，要创建新版本。

### 6.4 纠偏流程

用户反馈：

```text
ta 不会这样说
```

系统流程：

1. 取最近 assistant message。
2. 取用户反馈。
3. LLM 生成 correction_rule。
4. 写入 character_corrections。
5. 下次聊天立即注入 correction rules。
6. 定期把高频 correction merge 到 persona 新版本。

---

## 7. API 设计

### 7.1 Auth

```text
POST /api/auth/signup
POST /api/auth/login
POST /api/auth/logout
GET  /api/auth/me
```

### 7.2 Characters

```text
POST   /api/characters
GET    /api/characters
GET    /api/characters/{id}
PATCH  /api/characters/{id}
DELETE /api/characters/{id}
```

创建角色请求：

```json
{
  "slug": "first-love",
  "display_name": "初恋",
  "relationship_type": "ex_partner",
  "description": "大学时期在一起三年，毕业后分开。",
  "metadata": {
    "mbti": "ENFP",
    "zodiac": "双子座",
    "tags": ["话痨", "深夜emo", "嘴硬心软"]
  }
}
```

### 7.3 Sources

```text
POST /api/characters/{id}/sources/upload-url
POST /api/characters/{id}/sources
GET  /api/characters/{id}/sources
POST /api/characters/{id}/sources/paste
```

### 7.4 Build

```text
POST /api/characters/{id}/build
GET  /api/jobs/{jobId}
```

### 7.5 Chat

```text
POST /api/chat/conversations
GET  /api/chat/conversations/{id}
POST /api/chat/conversations/{id}/messages
```

发送消息：

```json
{
  "content": "你还记得我们第一次去海边吗？",
  "options": {
    "voice": false,
    "explain_retrieval": false
  }
}
```

返回：

```json
{
  "message_id": "uuid",
  "content": "就那个晒得要死的下午吗。你还买了两瓶冰汽水，结果自己那瓶掉沙子里了。",
  "retrieval_debug": null,
  "safety_flags": []
}
```

### 7.6 Correction

```text
POST /api/characters/{id}/corrections
GET  /api/characters/{id}/corrections
DELETE /api/characters/{id}/corrections/{correctionId}
```

请求：

```json
{
  "conversation_id": "uuid",
  "assistant_message_id": "uuid",
  "feedback": "ta 不会说这么长，应该更冷淡一点"
}
```

### 7.7 Memory / Persona

```text
GET /api/characters/{id}/memory
GET /api/characters/{id}/persona
GET /api/characters/{id}/versions
POST /api/characters/{id}/rollback
```

### 7.8 Graph

```text
GET /api/characters/{id}/graph/overview
GET /api/characters/{id}/graph/search?q=海边
GET /api/characters/{id}/graph/events/{eventId}
```

---

## 8. MVP 开发计划

### 8.1 MVP 范围

第一版不要做太大。建议只做：

1. Web 登录。
2. 创建角色。
3. 粘贴文本/上传 txt。
4. 解析 QQ/微信 txt 的基础格式。
5. 生成 persona + memory。
6. ArangoDB Vector Index 检索。
7. 网页聊天。
8. 用户纠偏。
9. 版本记录。
10. 基础风控。

暂时不做：

- 真人语音克隆
- 移动 App
- 微信/QQ Bot 接入
- 公共角色广场
- 复杂计费
- 多人协作
- 全量图片 OCR 自动理解
- 自建高并发 OCR/GPU 推理集群

### 8.2 MVP 技术栈

前端：

```text
Next.js + TypeScript + Tailwind + shadcn/ui
```

后端：

```text
FastAPI + SQLAlchemy + Alembic + Pydantic
```

数据库：

```text
PostgreSQL 16
ArangoDB 3.12.9+，启用 --vector-index
ArangoDB Vector Index + Graph
Redis
```

存储：

```text
Cloudflare R2 或 S3
```

部署：

```text
Docker Compose 起步
后续迁 Kubernetes / ECS / Fly.io / Render / Railway
```

### 8.3 目录结构

```text
ex-skill-webapp/
  frontend/
    app/
    components/
    lib/
    package.json
  backend/
    app/
      main.py
      api/
      core/
      db/
      models/
      schemas/
      services/
      llm/
      workers/
    alembic/
    pyproject.toml
  infra/
    docker-compose.yml
    postgres/
    arango/
    redis/
  docs/
    architecture.md
    database-schema.md
    graph-schema.md
    retrieval.md
    safety.md
  scripts/
    seed.py
    rebuild_graph.py
    reembed_character.py
```

### 8.4 里程碑

#### Milestone 1：基础骨架

- Next.js 项目初始化
- FastAPI 项目初始化
- Docker Compose 启动 Postgres/Redis/ArangoDB
- Alembic 初始化
- 用户表和角色表
- 基础登录

验收：

- 用户可以注册登录。
- 可以创建角色。

#### Milestone 2：素材上传与解析

- 支持粘贴文本。
- 支持 txt 上传。
- 支持图片/PDF/Office 上传后调用 mineru.net 转 Markdown。
- 支持 QQ/微信简单文本解析。
- 写入 source_fragments。

验收：
