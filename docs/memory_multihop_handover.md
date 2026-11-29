# 结构化记忆落库 + 无 Neo4j 多跳召回：计划与交接

- **状态**：已实现并接线（2026-11-30），落地记录见第 11 节；第 0–10 节保留为设计依据。
- **前置结论**：不装 Neo4j / Docker / Java，不新增依赖，多跳关系召回在现有 SQLite 事实层上实现。
- **对应任务**：G1（把结构化记忆接进每回合 + 多跳图适配器），约束 C1（零新依赖、默认不调模型、失败不影响回合）。
- **读者**：接手维护的人（或下一个会话里的 agent）。第 11 节是当前实现与验证，第 1、10 节是查证用的证据索引。

---

## 0. 一页速览

现在有三层记忆，其中「实体关系图谱」这一层是空的，原因不是配置错，而是**写入链路从没接上**：

1. 每回合的 LLM 抽取会产出 `entities/relationships`，但只写进 Neo4j 的 GraphEngine（`game_session.py:1960-1996`）；没有 Neo4j 时这条路径整体跳过。
2. 真正带时间窗的 Graphiti 层，在 `NEO4J_PASSWORD` 为空时连引擎都构造不出来（`routes_game_common.py:457-463`），写入函数 `_graph_mirror_sink` 直接 `return None`（`routes_engine_actions.py:270-272`）。
3. 结构化事实层（`MemoryFactStore` + `MemoryIngestionPipeline`）**代码完整、默认开启、但每回合没有人调用**——全项目只有 `POST /api/memory/ingest` 一个调用点（`routes_memory.py:224`），前端从不调。
4. 多跳召回器 `GraphRetriever` 存在，但唯一的注入点 `build_graph_channel` 在拿不到 Graphiti 时返回 `None`，所以这个通道在真实路径上一直是死代码（`routes_game_common.py:466-487` 的注释自己承认了这点）。

**要做的三件事**：

| 步骤 | 做什么 | 主要文件 | 规模 |
|---|---|---|---|
| 1 | 每回合提交后异步跑 `MemoryIngestionPipeline.ingest`，把事实写进 `memory.db` | `services/game_session.py` | ~40 行 + 测试 |
| 2 | 新增 `SqliteGraphEngine/SqliteGraphChannel`：从事实三元组建邻接表做 BFS（≤2 跳），产出 `GraphRetriever` 认识的事实记录 | 新文件 `services/retrieval/sqlite_graph.py` | ~200 行 + 测试 |
| 3 | 把通道接进两个槽：记忆召回的 `hybrid_rank`（新增 `graph=` 参数）与知识召回的 `build_graph_channel` 回落 | `retrieval/memory_retrieval.py`、`engines/memory_engine.py`、`api/routes_game_common.py` | ~40 行 |

**为什么顺序不能反**：不先接写入，图里永远没有边，适配器写得再好也只能返回空。

**一句诚实的边界**：默认的确定性抽取只覆盖 5 类事件（物品/战斗/战力/时间跳跃/移动），所以第一版的多跳对「谁救了谁」这类**叙事关系**大概率召不回来——那类关系只能靠 LLM 抽取。机制正确性与抽取覆盖度是两件事，第 4.2 节的「可选增强」给了 LLM 抽取开关（默认关），第 6 节验收分成「合成事实验证机制」和「真实剧本验证效果」两档。

---

## 1. 现状与证据

### 1.1 三层记忆，两条图谱线

| 层 | 组件 | 存储 | 默认状态 | 喂给叙述模型吗 |
|---|---|---|---|---|
| 晶体记忆（五路融合） | `memory_engine.py` + `retrieval/memory_retrieval.py` | 事件库 / 内存晶体 | **开**（`MEMORY_RETRIEVAL` 默认 `hybrid`，`memory_engine.py:74-83`） | 是，经 `build_context_window` |
| 结构化事实 | `db/memory_fact_store.py` + `services/memory_ingestion.py` | 独立 `memory.db`（`default_db_path` `memory_fact_store.py:54-56`，`MEMORY_DB_PATH` 可覆盖） | 挂上了，但**没人写** | 仅通过 `_fact_channel` 单跳 |
| 图（Neo4j / Graphiti） | `engines/graph_engine.py`、`engines/graphiti_engine.py` | Neo4j | **无 Neo4j 时整层不工作** | 仅 `memory_engine.py:1479-1513` 一处 |

### 1.2 为什么「实体关系图谱」是空的（四个原因叠加）

1. **Neo4j 根本没起**：`GET /api/health/neo4j` 返回 `{"status":"unavailable","error":"…WinError 1225…"}`，7474/7687 无监听；本机没有 `docker` 命令、没有 Docker Desktop、`java` 不在 PATH。
2. **配置是空的**：`self-engine/.env` 没有 `NEO4J_*` 条目。
3. **即使起了 Neo4j 也不会写 Graphiti**：`backend/.venv` 里有 `neo4j 6.4.1`，但没有 `graphiti-core`（它是可选依赖，`README.md:534`）；`GraphitiEngine` 构造失败只记一条 `info` 就返回 `None`。
4. **没有密码时写入被静默跳过**：`_graph_mirror_sink`（`routes_engine_actions.py:261-304`）在 `NEO4J_PASSWORD` 为空时直接返回 `None`（`:270-272`）。

### 1.3 已经写好但没接上的东西（这就是「有现成实现」的依据）

- **五路融合记忆召回**：`memory_retrieval.py:12-20` 写明 `query → entity resolution → bm25 / alias / temporal(fact) → RRF → provenance rerank → budget`；通道常量在 `:46-50`；`hybrid_rank` 在 `:294-309`（**没有 graph 参数**），vector 通道在 `:347-357` 作为「可选通道」的范式——多跳通道照抄这一段即可。
- **单跳事实通道**：`_fact_channel`（`:216`）在 `:343` 被调用，数据来自 `fact_docs_from_store(self._facts, campaign_id)`（`memory_engine.py:1103` 传入，构造在 `memory_retrieval.py:419-452`）。
- **实体别名解析**：`entity_index.py`（NFKC + casefold，CJK 子串、Latin 整词）；`build_entity_index_from_store`（`memory_retrieval.py:488-499`）。
- **事实模型**：`models/memory.py:251-319` `MemoryFact`（`subject_id/predicate/object_value/confidence/importance/status/valid_from/valid_until/source_event_ids/observer_ids/supersedes_fact_id/recorded_at`），`is_current` 在 `:309-319`，`render_line` 在 `:321+`。
- **抽取管线**：`MemoryIngestionPipeline`（`memory_ingestion.py:555`），`ingest(campaign_id, *, limit=40, dry_run=False, after=None)` 在 `:765-818`，`ingest_event` 在 `:820-837`，`build_pipeline(event_store, fact_store, llm=None)` 在 `:840-844`。模块 docstring（`:1-27`）说明设计：确定性优先、LLM 只提议、证据校验、冲突检测、幂等（`ingest` 自带 cursor，`collect` 按 `get_cursor` 增量取，`:583-597`）。
- **确定性抽取器**：`DeterministicExtractor`（`:202-338`），只处理 `INVENTORY / COMBAT_RESULT / POWER_LEVEL_UPDATE / TIMESKIP / PLAYER_ACTION`，产出 `carrying / used_item / lost_item / combat_outcome / power_level / time_skipped_seconds / current_location`。
- **多跳骨架**：`retrieval/graph_retriever.py`——`GraphRetriever`（`:37-127`）只要求引擎实现 `await engine.search(campaign_id, entity, limit)` 返回 `[{fact, valid_at, invalid_at}]`（`:78-80`）；打分 `:107` = `(2.0/hop) + (0.5*connected) - (0.001*position)`；`SyncGraphAdapter`（`:130-159`）把异步引擎包成同步 `.search(query_text)`。`graph_query.py:58-69` 有 `GraphQuery(max_hops=2)` 与 `build_graph_query`。
- **目标用例已经写好了**：`memory_evaluation.py:231` `EvalCase("multihop_query", RETRIEVAL, "the sister of the man who rescued me", expected=("rescue",))`。

### 1.4 地图为什么不受影响（回答用户当时的疑问）

`MiniMap.jsx:48-67` 的 `loadWorldPlaces` 从 `fetchCampaignWorldState` 的 `world_id` 读 `locations/exits`；`:90-97` 在 `/world-graph` 没有 `LOCATION` 节点时还会回落。所以「图谱服务未连接」只影响实体关系这一层，地图、物品、任务都走各自的存储。前端提示的「知道了」存在 `localStorage['lunar_graphHintDismissed']='1'`（`App.jsx:96/109`），文案在 `App.jsx:199-219`；**本次不改前端文案**（第 3 节非目标）。

---

## 2. 三个缺口

| 编号 | 缺口 | 证据 | 本次是否解决 |
|---|---|---|---|
| A | 事实层每回合没人写，所以图是空的 | `MemoryIngestionPipeline` 仅被 `routes_memory.py:224` 调用；前端 `src` 无 ingest 调用；回合流程无调用 | **是**（步骤 1） |
| B | 向量通道依赖 embedding provider | `retrieval_embedding.py:91-114`；`embedding_provider.py:69-123` 在未配置时回落 custom→openai→local | 否（与本任务无关，保持现状） |
| C | `ingest()` 从不写 `memory_relations` 表 | `commit()`（`memory_ingestion.py:624-681`）只写 facts/evidence/entities/cursor；`add_relation` 仅测试用（`tests/services/test_memory_ingestion.py:458-463`） | **绕过**：邻接表直接从 `memory_facts` 的 subject/object 构建，不依赖 relations 表 |

> 缺口 C 是本次调查最重要的发现之一：如果按「relations 表是多跳的边」去设计，会得到一张永远为空的图。**边必须从 facts 推出来。**

---

## 3. 目标 / 非目标

**目标**
1. 每个回合提交后，把新事件增量抽取成事实并落库；幂等、可重放、失败不影响回合。
2. 提供一个不依赖 Neo4j 的图通道，能从事实三元组做 ≤2 跳遍历，喂进既有的 RRF 融合与重排。
3. 记忆召回路径与知识召回路径都能用上它；没有它时行为与今天完全一致。

**非目标（刻意不做）**
- 不引入 Neo4j / Docker / Java / graphiti-core / 任何新 pip 依赖。
- 不实现 Cypher 子集、变长路径、否定、聚合——路径长度就是配置里的 `max_hops`。
- 不改前端「图谱服务未连接」的文案与逻辑（那是 Neo4j 探测，与本次无关）。
- 不动向量通道与 embedding 配置。
- 不做图可视化。

---

## 4. 设计

### 4.1 数据流：前 vs 后

```
现在：
  回合事件 ──► 事件库 ──► 晶体记忆（五路融合，含单跳 fact 通道）──► 提示词
                    ╲
                     ╲──► （事实层：没人调用，空）
                      ╲──► Graphiti / Neo4j（未配置，跳过）

之后：
  回合事件 ──► 事件库 ──► 晶体记忆
                    │            └─► hybrid_rank(..., graph=SqliteGraphChannel)  ← 新增多跳通道
                    │
                    └──► MemoryIngestionPipeline.ingest（每回合，后台）
                              └──► memory.db: memory_facts ──► SqliteGraphEngine（BFS ≤2 跳）
                                                                    ▲
  知识召回 build_graph_channel：Graphiti 不可用时改用它 ─────────────┘
```

### 4.2 写入：时机、模式、幂等

**落点**：`game_session.py:2015-2016`，即 `await self._ingest_to_graphiti(clean_response, "narrator_response")` 之后。这里是回合已经落完事件、叙述已产出、收尾动作集中的位置。

**为什么不用 `await` 同步等**：`ingest` 内部 `collect → propose → commit` 会访问事件库与事实库。虽然确定性抽取很快，但把一次数据库写入塞进流式响应的尾声没有收益。用现成的 fire-and-forget 助手 `_track_task`（`game_session.py:1082-1095`，会自动加 `_pending_tasks` 并在异常时记 error）：

```python
# game_session.py，紧跟 2016 行之后
self._track_task(self._ingest_memory_facts())
```

**副作用要注意**：`pause()`（`:1044-1048`）会 cancel 所有 `_pending_tasks`。玩家中途离开时最后一次 ingest 可能被取消——这不是 bug（下次进游戏 `drain_pending_tasks`/`ingest` 会补，因为 cursor 没前进），但要在文档里说清楚。

**幂等**：`ingest` 用 ingest cursor 表（`get_cursor` 返回 `{campaign_id, last_event_created_at, last_event_id, processed_events}`，`memory_fact_store.py:730-748`；`set_cursor` 在 `memory_ingestion.py:811-817` 调用）做增量，同一批事件跑两遍不会重复建事实（`commit` 里 `created` 为假时走 `reinforced/skipped_duplicate`，`:650-669`）。**不要自己算「本回合有哪些事件」再传给 ingest**，交给 cursor。

**开关**：`MEMORY_FACT_INGEST=0` 关闭（默认开）。检查位置放在 `_ingest_memory_facts` 的第一行，风格照抄 `routes_game_common.py:116`：

```python
if os.environ.get("MEMORY_FACT_INGEST", "1").strip().lower() in {"0", "false", "no", "off"}:
    return
```

**可选增强（默认关）**：接 LLM 抽取。`build_pipeline` 的第三参数是 `llm`（`:840-844`），传了就启用 `LLMFactExtractor`（`:577`、`:610-620`，失败只进 `report.extractor_errors`，不会抛）。因为 C1 要求「默认不调模型」，用独立开关 `MEMORY_FACT_LLM_EXTRACT=1` 控制，且只在开关打开时才把 `self._narrator` 的 llm 传进去。

**怎样拿到 fact store**：不要改 `GameSession.__init__` 的签名（那会牵动 `routes_game_common.py:411-446` 和大量测试）。`MemoryEngine` 已经有公开属性 `fact_store`（`memory_engine.py:493-495`）与 `set_fact_store`（`:490`），装配在 `routes_game_common.py:109-132`：

```python
def _fact_store(self):
    return getattr(self._memory, "fact_store", None)
```

**方法骨架**（写在 `_ingest_to_graphiti` 旁边，保持同类方法聚在一起）：

```python
async def _ingest_memory_facts(self) -> None:
    """Turn the events this session already stores into structured facts.

    Derived index, never authority: a failure here costs recall quality, not
    the turn, so every error is logged and swallowed.
    """
    if os.environ.get("MEMORY_FACT_INGEST", "1").strip().lower() in {"0", "false", "no", "off"}:
        return
    store = getattr(self._memory, "fact_store", None)
    if store is None:
        return
    try:
        from app.services.memory_ingestion import build_pipeline

        llm = None
        if os.environ.get("MEMORY_FACT_LLM_EXTRACT", "").strip().lower() in {"1", "true", "yes", "on"}:
            llm = getattr(self._narrator, "_llm", None)
        pipeline = build_pipeline(self._event_store, store, llm=llm)
        report = await pipeline.ingest(self.campaign_id)
        if report.consumed_events:
            logger.info(
                "facts ingested for %s: %s events, %s created",
                self.campaign_id, report.consumed_events, report.facts_created,
            )
        # New edges mean the cached adjacency is stale.
        invalidate_graph_index(self.campaign_id)
    except Exception:  # noqa: BLE001 - derived index; the turn already succeeded
        logger.warning("fact ingestion failed for %s", self.campaign_id, exc_info=True)
```

> `report` 是 `memory_ingestion.py:163-197` 的 `IngestReport`，字段已核对：`campaign_id / consumed_events / proposals / facts_created / facts_reinforced / candidates / activated / disputed / superseded / rejected / skipped_duplicate / extractor_errors / dry_run / fact_ids`。
>
> `os` 已经在 `game_session.py:7` 导入，不需要加 import。

### 4.3 适配器：两个协议，一份 BFS 核心

`GraphRetriever` 期望的是**异步**引擎（`graph_retriever.py:78-80`），`RetrievalService` 与 `hybrid_rank` 期望的是**同步** `.search(query_text)` 对象（`retrieval_service.py:96-97`）。

⚠️ **不要**用 `SyncGraphAdapter` 包我们的 SQLite 实现。它在检测到已有运行中的事件循环时直接返回 `[]`（`graph_retriever.py:148-154`），而 `_hybrid_recall` 正是从 async 的提示词装配路径里被同步调用的——套上去会得到一个永远空的通道，而且日志只留一句 `graph channel skipped`。这正是 `build_graph_channel` 在真实路径上「接上了也不起作用」的隐患之一。

所以：**BFS 核心做成纯同步函数**，外面套两个薄壳：

```python
# backend/app/services/retrieval/sqlite_graph.py

CHANNEL = "graph"

class SqliteGraphEngine:
    """Graphiti-compatible async engine over the structured fact store."""
    def __init__(self, fact_store, *, max_hops: int = 2, max_facts: int = 2000,
                 max_nodes: int = 64, ttl_seconds: float = 2.0): ...

    async def search(self, campaign_id: str, entity: str, limit: int = 8) -> List[dict]:
        # 同步实现 + async 外壳：只为了让 GraphRetriever 能直接用
        return self._collect(campaign_id, [entity], limit=limit, min_hop=1)

    def _collect(self, campaign_id, entities, *, limit, min_hop) -> List[dict]:
        index = self._index(campaign_id)
        walked = index.walk(entities, max_hops=self._max_hops)
        ordered = index.rank(walked, min_hop=min_hop)
        return [index.record(text) for text in ordered[:limit]]

class SqliteGraphChannel:
    """Sync channel for RetrievalService / hybrid_rank (protocol: .search(str))."""
    def __init__(self, engine: SqliteGraphEngine, campaign_id: str, *,
                 known_names: Sequence[str] = (), min_hop: int = 1,
                 per_entity_limit: int = 8): ...

    def search(self, query_text: str = "") -> List[RetrievedDoc]:
        # 实体识别走 mentioned_names(text, EntityIndex)（entity_index.py:228），
        # 索引由 build_entity_index_from_store 构建（memory_retrieval.py:488-499）
        entities = self._entities_in(query_text)
        if not entities:
            entities = [query_text.strip()] if query_text.strip() else []
        docs = ...
        return docs  # doc_id=f"graph:{campaign}:{text[:80]}", channel=CHANNEL
```

**为什么两个壳而不是一个**：异步壳只服务 `GraphRetriever`（知识路径的旧协议，也是单测里最方便的形状）；同步壳服务 `RetrievalService` 与 `hybrid_rank`。两者共用一个 `_Index`，不存在第二套遍历逻辑。

### 4.4 BFS 语义（要实现的规则，逐条可测）

**节点集合**（`_Index` 构建时确定）：
- `fact_store.list_entities(campaign_id, limit=500)`（`memory_fact_store.py:664`，返回 `MemoryEntity`，字段见 `models/memory.py:366`，名字取 `.name`）里的实体名；
- ∪ 所有事实的 `subject_id`；
- 归一化**直接复用** `models/memory.py:241-248` 的 `normalize_alias(name)`（NFKC + casefold + 空白折叠，文档注释明确说 "Eileen" / "ｅｉｌｅｅｎ" / " Eileen " 折成同一个）。不要自己再写一个 `_norm`，两套归一化早晚会分叉。
- 从查询文本里认实体**直接复用** `entity_index.py:228` 的 `mentioned_names(text, index)`（CJK 子串、Latin 整词），索引由 `build_entity_index_from_store`（`memory_retrieval.py:488-499`）构建。

**边**：对每条事实 `(subject, predicate, object_value)`，
- 永远加一条 `subject → object` 的有向边，边上挂着该事实的渲染文本；
- **只有当 `object` 也属于节点集合时**才加 `object → subject` 的反向边。否则 `object` 是字面量（物品名、数字、`"win vs 铁卫"` 这种复合串），是死胡同，不是节点——这条规则决定图不会退化成「所有事实互相连通」的噪声团。
- `predicate` 不进节点集合，只用于渲染与将来的过滤。

**渲染文本**：`f"{subject_id} {predicate} {object_value}"`。不要用 `MemoryFact.render_line`——它带「仅 X 知道」和时间窗后缀，会污染 `GraphRetriever` 的 `token_set` 重合度计算（`graph_retriever.py:99-103`）。

**遍历**：从命中实体出发做 BFS，`hop` 从 1 计，最多 `max_hops`（默认 2）。同一事实被两条路径走到时取较小 hop。节点数上限 `max_nodes`（默认 64）防止宽图爆炸；事实读取上限 `max_facts`（默认 2000）。

**排序**：`(hop 升序, importance 降序, recorded_at 降序)`。`GraphRetriever` 自己的公式（`:107`）已经给了 2.0/hop 的衰减，但它在 `:93` 把 hop 硬编码成 1（`min(hops.get(text, max_hops), 1)`），所以**多跳信息必须由我们在排序阶段体现，不能指望它**。

**时间窗**：`valid_from/valid_until` 转成 ISO 字符串放进 `{"valid_at", "invalid_at"}`，让 `filter_valid`（`graph_retriever.py:98`）继续生效。默认只取 `find_facts` 的默认 `statuses`（即当前可信的状态）；不传 `statuses=None`。

**观察者视角：第一版不过滤**。`MemoryFact.observer_ids` 表示「只有这些人知道」，正确语义是「查询者不在 observer 里就要排除」。但图通道目前拿不到「查询者是谁」（记忆召回是按场景实体查的，不是按角色查的）。**明确记为已知限制**，不要半吊子过滤——那会让某些事实彻底消失且无人察觉。要做的话，给 `SqliteGraphChannel` 加 `viewer_ids` 参数，在 `rank` 里跳过 `observer_ids and viewer not in observer_ids` 的事实，并在测试里固定语义后再接。

**去重与 min_hop**：记忆路径上，1 跳事实已经由 `_fact_channel` 处理过（`memory_retrieval.py:343`）。若图通道再返回同样的 1 跳事实，RRF 会给它双倍权重（`reciprocal_rank_fusion` 本来就会让多通道命中的文档上浮，这里是我们自己造成的偏差）。因此：
- `hybrid_rank` 传 `min_hop=2`，只贡献「关键词通道找不到的」多跳事实；
- 知识路径（`build_graph_channel`）没有 fact 通道，传 `min_hop=1`。

### 4.5 索引缓存

`find_facts(limit=2000) + list_entities` 每次调用都是两次全表扫，而一回合会按场景实体查 1～8 次。用**带 TTL 的进程级缓存**：

```python
_INDEX_CACHE: dict[str, tuple[float, _Index]] = {}
_TTL = 2.0  # 秒

def invalidate_graph_index(campaign_id: str) -> None:
    _INDEX_CACHE.pop(campaign_id, None)
```

TTL 这么短是因为事实只在回合结束时变；`_ingest_memory_facts` 落库后主动 `invalidate`（见 4.2），TTL 只是兜底。缓存要加锁或依赖「GIL + 幂等重建」——重建的代价可接受，别为它引入 threading 锁复杂度；说明清楚即可。

### 4.6 `hybrid_rank` 新增 graph 槽

照着 vector 通道（`memory_retrieval.py:347-357`）写，改动三处：

1. `memory_retrieval.py:46-50` 旁边加 `CHANNEL_GRAPH = "graph"`；
2. `hybrid_rank` 签名（`:294-309`）在 `vector` 之后加 `graph: Optional[object] = None`；
3. 在 vector 块之后加：

```python
if graph is not None:
    try:
        ranked_lists.append(list(graph.search(result.query) or []))
    except (RuntimeError, ValueError, TypeError, KeyError, LookupError, OSError) as exc:
        result.degraded.append(CHANNEL_GRAPH)
        result.errors.append(f"{CHANNEL_GRAPH}: {type(exc).__name__}: {exc}")
        logger.warning("graph channel failed for a memory query", exc_info=True)
```

**通道顺序有讲究**：graph 放在 vector **之前**（即 bm25/alias/engine/fact/graph/vector）。RRF 只吃名次，顺序影响很小，但 `result.channels` 的计数顺序会进 trace，调试时希望「确定的通道」排在「语义兜底」前面。

**调用点**：`memory_engine.py:1099-1109`，加一行 `graph=self._graph_channel(campaign_id),`，并在 `MemoryEngine` 里加：

```python
def _graph_channel(self, campaign_id: str):
    if self._facts is None:
        return None
    if os.environ.get("MEMORY_GRAPH_CHANNEL", "1").strip().lower() in {"0", "false", "no", "off"}:
        return None
    try:
        from app.services.retrieval.sqlite_graph import SqliteGraphChannel, SqliteGraphEngine

        return SqliteGraphChannel(
            SqliteGraphEngine(self._facts),
            campaign_id,
            known_names=self._known_names(campaign_id),  # list_entities 的 name
            min_hop=2,
        )
    except (ImportError, OSError, RuntimeError, ValueError, TypeError) as exc:
        logger.debug("graph channel unavailable: %s", exc)
        return None
```

失败返回 `None` 而不是抛：`hybrid_rank` 的调用点只捕获几类异常（`:1110`），一个 `AttributeError` 会穿透成 500。

### 4.7 知识路径回落

`build_graph_channel`（`routes_game_common.py:466-487`）在 `_get_graphiti_engine()` 返回 `None` 时，改为回落到 SQLite 通道而不是 `return None`：

```python
engine = _get_graphiti_engine()
if engine is None:
    store = getattr(_memory, "fact_store", None)
    if store is None:
        return None
    from app.services.retrieval.sqlite_graph import SqliteGraphChannel, SqliteGraphEngine

    return SqliteGraphChannel(
        SqliteGraphEngine(store), campaign_id,
        known_names=list(known_names or ()), min_hop=1,
    )
```

返回值只需满足 `RetrievalService` 的 `graph.search(query_text)` 协议（`retrieval_service.py:96-97`），`SqliteGraphChannel` 正好满足。**Graphiti 存在时优先用 Graphiti**——它的时序语义更丰富，SQLite 只是回落。

---

## 5. 实施步骤（按 PR 拆，每步可独立验证）

### 步骤 1：每回合落库

- 改 `backend/app/services/game_session.py`：
  - 新方法 `_ingest_memory_facts`（骨架见 4.2），放在 `_ingest_to_graphiti`（`:2708-2719`）之后；
  - `:2016` 之后加 `self._track_task(self._ingest_memory_facts())`；
  - 导入 `os` 若未导入（文件里大概率已有，先看头部）。
- 测试 `backend/tests/services/test_game_session_fact_ingest.py`：
  1. 造一个 session + 内存/临时 fact store，append 一条 `INVENTORY` 事件，调 `_ingest_memory_facts()`，断言 `find_facts` 有 `carrying` 事实且 cursor 前进；
  2. 再调一次，断言 `facts_created == 0`（幂等）；
  3. 把 `fact_store` 换成一个 `ingest` 必抛异常的假对象，断言方法不抛；
  4. `MEMORY_FACT_INGEST=0` 时断言一行都不写（`monkeypatch.setenv`）。
- 手动验证：打 3 个回合后查 `memory.db`（路径 `MemoryFactStore.default_db_path()`）：

```powershell
cd E:\se\self-engine\backend
.venv\Scripts\python.exe -c "from app.db.memory_fact_store import MemoryFactStore,default_db_path; s=MemoryFactStore(default_db_path()); print(s.get_cursor('YOUR_CAMPAIGN_ID')); print(len(s.find_facts('YOUR_CAMPAIGN_ID', limit=1000)))"
```

### 步骤 2：SQLite 图适配器

- 新文件 `backend/app/services/retrieval/sqlite_graph.py`，实现 4.3 的两个壳 + 4.4 的规则 + 4.5 的缓存。
- 测试 `backend/tests/services/test_sqlite_graph.py`（全部用临时 fact store 直接 `add_fact`，不走 ingest，保证测的是遍历而不是抽取）：
  1. **相邻**：A rescued B → `search(A)` 命中该边；
  2. **对象字面量不成节点**：`PLAYER carrying 生锈钥匙` 时，从「生锈钥匙」出发不应把 PLAYER 的其它事实全拖出来；
  3. **两跳**：A rescued B、B sister C、C located 医务室 → 从 C 出发 `max_hops=2` 命中 A 的边，`max_hops=1` 不命中；
  4. **hop 排序**：1 跳事实排在 2 跳之前；
  5. **时间窗**：`valid_until` 已过期的事实被 `filter_valid` 滤掉；
  6. **min_hop**：`min_hop=2` 时不返回 1 跳边；
  7. **缓存失效**：`invalidate_graph_index` 之后新建的事实立刻可见；
  8. **空输入**：未知实体返回 `[]`，不抛。

### 步骤 3：接线与端到端验证

- 改 `retrieval/memory_retrieval.py`（4.6 的 1-3）、`engines/memory_engine.py`（`_graph_channel` + 调用点）、`api/routes_game_common.py`（4.7 回落）。
- 测试：
  1. `tests/services/test_retrieval_memory.py` 加一例：传入一个 `graph=` 假通道，断言它的 doc 出现在 `HybridResult` 里，且 `degraded` 不含 `graph`；
  2. 假通道 `search` 抛 `RuntimeError` 时，断言 `result.degraded == ["graph"]` 且其余通道照常返回；
  3. `build_graph_channel` 在 `_get_graphiti_engine()` 返回 `None` 且 fact store 可用时返回非 `None`（`monkeypatch` 注入 `_memory` 的 fact store）；
  4. 端到端：临时 store 直接写入 `(A rescued B)`、`(B sister C)`，`SqliteGraphChannel(..., min_hop=2).search("C")` 返回含 `rescue` 的文本——这就是 `memory_evaluation.py:231` 那个 `multihop_query` 用例要的形状。

---

## 6. 验收标准

**机制级（必须全过，用合成事实）**
1. 任意一回合结束后，`memory_facts` 有新增行、cursor 前进；重放同一回合不产生重复行。
2. 无 Neo4j（`/api/health/neo4j` 仍 `unavailable`）时，`build_graph_channel(...)` 返回非 `None` 对象，且 `hybrid_rank` 的 trace 里 `channels.graph > 0`（≥2 跳事实存在时）。
3. 1 跳不重复计权：`hybrid_rank` 里的 graph 通道只含 hop≥2 的边。
4. 图通道内部异常时：`degraded` 含 `graph`，其余通道结果不变，回合不失败。
5. `MEMORY_FACT_INGEST=0` / `MEMORY_GRAPH_CHANNEL=0` 时行为与改动前完全一致。
6. 全量 pytest 通过且数量不减少；前端 `npm --prefix frontend run build` 通过（本次不碰前端，但它是仓库的提交门槛）。

**效果级（尽力，用真实剧本）**
7. 三章主线走完后，能从一条「间接关系」的问题里召回 2 跳事实。**前提**：默认确定性抽取只产 5 类谓词，真实剧本的多跳大概率需要 `MEMORY_FACT_LLM_EXTRACT=1` 才会有「谁救谁」这类边。达不到时**不要**改验收标准，而是在交付说明里写清「覆盖度受抽取器限制」，并把可选开关的实测数据附上。

---

## 7. 测试与命令

按 `self-engine/AGENTS.md`：

```powershell
cd E:\se\self-engine\backend
$env:TEMP='E:/se/self-engine/.tmp'; $env:TMP=$env:TEMP
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider                  # 全量
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/services/test_sqlite_graph.py  # 单文件
```

- 必须设 `TEMP/TMP`（正斜杠），否则 pytest 报 `No usable temporary directory found`；
- 必须加 `-p no:cacheprovider`，否则 `.pytest_cache` 写入被拒。

前端（未改动也应跑，作为门槛）：`npm --prefix frontend run build`。

提交：**不要在 shell 里跑 `git`**，沙箱下 `.git/index.lock` 会 Permission denied。用 `run_code` 里的 `node:child_process`，并显式列路径，**不要 `git add -A`**（历史上曾把 2 万多个文件提交进 master）。

---

## 8. 风险与缓解

| 风险 | 影响 | 缓解 |
|---|---|---|
| 抽取质量决定一切，确定性抽取覆盖太窄 | 多跳召回在真实剧本里几乎无症状 | 承认它：效果级验收单列；提供 `MEMORY_FACT_LLM_EXTRACT=1` 可选开关，默认关（C1） |
| ingest 写进回合尾声，拖慢流式响应 | 玩家感到卡顿 | 用 `_track_task` 后台跑；确定性抽取本身不联网，事件量按 `DEFAULT_BATCH=40` 收敛（`memory_ingestion.py:92`） |
| `pause()` 取消后台任务，最后一次 ingest 丢失 | 上一回合的事实晚一个回合才可见 | 可接受（cursor 未前进，下次自动补）；在 docstring 里写明 |
| 图通道把 1 跳事实重复计入 RRF | 某些记忆被过度加权 | `min_hop=2`（4.4）；测试断言通道里没有 hop1 边 |
| 事实表增长后每次遍历变慢 | 提示词装配延迟 | TTL 缓存 + `max_facts=2000` + `max_nodes=64`；本项目每战役几百到几千条边，远未到瓶颈 |
| 观察者视角未过滤 | 玩家可能「知道」只有 NPC 知道的事 | 明记已知限制；不在第一版做半吊子实现 |
| 改 `GameSession` 主流程引入回归 | 回合失败 | 唯一插入点是 `_track_task` 一行；任何异常都被 `try/except` 吞掉；开关可整体关 |

**回滚**：把 `MEMORY_FACT_INGEST=0`、`MEMORY_GRAPH_CHANNEL=0` 设进 `.env`，行为即回到今天（事实层不写、图通道不接）。代码不需要 revert。

---

## 9. 交接须知

**必读顺序**（约 40 分钟）：
1. `backend/app/services/retrieval/memory_retrieval.py` 的 `:1-60`（模块说明与通道常量）、`:294-420`（`hybrid_rank` 全貌）；
2. `backend/app/services/retrieval/graph_retriever.py` 整个文件（153 行，是「多跳通道」的全部协议）；
3. `backend/app/services/memory_ingestion.py` 的 `:1-27`、`:555-600`、`:760-844`；
4. `backend/app/db/memory_fact_store.py` 的 `find_facts`（`:304-360`）与 `list_entities`（`:664`）；
5. `backend/app/api/routes_game_common.py` 的 `:100-135`、`:450-490`。

**已经查清、不要再重新调查的事**：
- 装了 Neo4j 也不会自动写：还差 `graphiti-core` 与 LLM/embedder，且 `_graph_mirror_sink` 无密码直接返回。所以「起个数据库试试」是死路。
- `memory_relations` 表是空的且未来也不会被 ingest 填——多跳的边必须从 `memory_facts` 推。
- 地图/物品/任务不依赖 Neo4j，别去「修复」它们。

**环境陷阱**：
- pytest 必须 `TEMP/TMP` + `-p no:cacheprovider`；
- git 必须经 `run_code` 的 `child_process`，显式列路径；
- 后端 8000、前端 5173 可能已在跑；改后端代码需要重启进程才生效（没有热重载）。

**开关与常量一览**

| 名称 | 位置 | 默认 | 作用 |
|---|---|---|---|
| `MEMORY_FACT_INGEST` | 新增（`game_session._ingest_memory_facts`） | `1` | 回合后是否抽取事实 |
| `MEMORY_FACT_LLM_EXTRACT` | 新增 | 空（关） | 是否启用 LLM 事实抽取 |
| `MEMORY_GRAPH_CHANNEL` | 新增（`memory_engine._graph_channel`） | `1` | 记忆路径是否接多跳通道 |
| `MEMORY_FACTS_ENABLED` | `routes_game_common.py:116` | `1` | 事实层整体挂载（已有） |
| `MEMORY_RETRIEVAL` | `memory_engine.py:74-83` | `hybrid` | 融合召回模式（已有） |
| `MEMORY_DB_PATH` | `memory_fact_store.py:54-56` | 默认路径 | 事实库位置（已有） |
| `max_hops` | `SqliteGraphEngine` | `2` | 遍历深度 |
| `min_hop` | `SqliteGraphChannel` | 记忆 `2` / 知识 `1` | 只上报的跳数门槛 |

---

## 10. 附录：行号索引（写于 2026-11-30，行号可能随提交漂移，以符号名 grep 为准）

| 位置 | 内容 |
|---|---|
| `services/game_session.py:129-154` | `GameSession.__init__` 参数（无 fact_store） |
| `services/game_session.py:1044-1048` | `pause()` 取消 `_pending_tasks` |
| `services/game_session.py:1082-1095` | `_track_task` fire-and-forget 助手 |
| `services/game_session.py:1960-1996` | LLM 结构化输出 → Neo4j GraphEngine 写入 |
| `services/game_session.py:2015-2016` | `_ingest_to_graphiti` 调用点（**步骤 1 插入位置**） |
| `services/game_session.py:2708-2719` | `_ingest_to_graphiti` 实现（异常只 warning） |
| `engines/memory_engine.py:486-499` | `fact_store` 属性 / `set_fact_store` / `set_graphiti` |
| `engines/memory_engine.py:1099-1109` | `hybrid_rank` 调用点（**步骤 3 插入 `graph=`**） |
| `engines/memory_engine.py:1479-1513` | 唯一真正把图事实喂进提示词的地方（当前走 Graphiti） |
| `services/retrieval/memory_retrieval.py:46-50` | 通道常量（加 `CHANNEL_GRAPH`） |
| `services/retrieval/memory_retrieval.py:216` / `:343` | `_fact_channel` 及调用（1 跳事实） |
| `services/retrieval/memory_retrieval.py:294-309` | `hybrid_rank` 签名（加 `graph`） |
| `services/retrieval/memory_retrieval.py:347-357` | vector 通道范式（graph 照此写） |
| `services/retrieval/graph_retriever.py:68-123` | `search_async`，引擎协议 `search(campaign_id, entity, limit)` |
| `services/retrieval/graph_retriever.py:93` | hop 硬编码为 1 |
| `services/retrieval/graph_retriever.py:107` | 打分公式 |
| `services/retrieval/graph_retriever.py:145-159` | `SyncGraphAdapter.search`：**有运行中 loop 时返回 `[]`** |
| `services/retrieval/retrieval_service.py:96-97` | graph 槽调用 `graph.search(query_text)` |
| `services/memory_ingestion.py:555-580` | 管线构造（`llm=None` 走确定性） |
| `services/memory_ingestion.py:765-818` | `ingest`（cursor 增量、幂等） |
| `services/memory_ingestion.py:840-844` | `build_pipeline` |
| `db/memory_fact_store.py:304-360` | `find_facts` |
| `db/memory_fact_store.py:664` / `:677` / `:730` | `list_entities(campaign_id, *, kind=None, limit=500)` / `add_relation` / `get_cursor` |
| `models/memory.py:241-248` | `normalize_alias`：现成的命名归一化，直接复用 |
| `services/retrieval/entity_index.py:228` | `mentioned_names(text, index)`：从文本认实体 |
| `services/memory_ingestion.py:163-197` | `IngestReport` 字段定义 |
| `api/routes_game_common.py:106` / `:109-132` | MemoryEngine 装配 + 挂 fact store |
| `api/routes_game_common.py:466-487` | `build_graph_channel`（**步骤 3 回落点**） |
| `api/routes_engine_actions.py:261-304` | `_graph_mirror_sink`（无密码返回 `None`，`:270-272`） |
| `services/memory_evaluation.py:231` | `multihop_query` 评测用例 |
| `frontend/src/App.jsx:96/109/199-219` | 「图谱服务未连接」提示与关闭记忆（本次不改） |
| `frontend/src/components/MiniMap.jsx:48-97` | 地图不依赖 Neo4j 的证据 |

---

## 11. 实现记录（代码已落地，2026-11-30）

第 0–10 节是实施前的计划，保留为设计依据；实际代码与计划有**三处有意偏差**（见 11.2），其余按计划实现。

### 11.1 落地清单

| 类型 | 文件 | 内容 |
|---|---|---|
| 新增 | `backend/app/services/retrieval/sqlite_graph.py`（416 行） | 一份 BFS 核心 + 两个薄壳：`FactGraphIndex` / `build_fact_graph` / TTL 缓存 / `SqliteGraphChannel`（同步，给记忆召回）/ `SqliteGraphEngine`（异步，给 `GraphRetriever`） |
| 新增 | `backend/tests/services/test_sqlite_graph.py` | 10 个测试：两跳、反向边、别名起点、字面量死胡同、状态过滤、通道门槛、引擎协议、缓存失效、开关关闭、空 store |
| 新增 | `backend/tests/services/test_fact_ingest_hook.py` | 5 个测试：回合事件落事实、开关关闭、无 store、store 抛错被吞、落库后缓存失效 |
| 修改 | `backend/app/services/retrieval/memory_retrieval.py` | `:51` 新增 `CHANNEL_GRAPH = "graph"`；`:310` `hybrid_rank` 新增 `graph=` 参数；vector 块之前插入 graph 块（异常只记 `degraded` / `errors`） |
| 修改 | `backend/app/engines/memory_engine.py` | `:34` 顶层 import；`:1045` 新增 `_graph_channel(campaign_id)`；`:1132` 调用 `hybrid_rank` 时传 `graph=self._graph_channel(campaign_id)` |
| 修改 | `backend/app/services/game_session.py` | `:173` 新增 `_fact_ingests`；`:2023` / `:2266` / `:2344` 三条回合路径各加一次 `self._track_task(self._ingest_memory_facts())`；`:2737` 新增 `_ingest_memory_facts`（开关判断、取 fact_store、可选 LLM、失败只 warning、落库后失效图缓存） |
| 修改 | `backend/app/api/routes_game_common.py` | `:466` 新增 `_sqlite_graph_engine()`；`:502` `build_graph_channel` 在 Graphiti 拿不到时回落到它，仍拿不到才返回 `None` |
| 修改 | `README.md` | 快速开始补「不装 Neo4j 也有关系召回」；数据层说明补 `memory.db` 用途；测试数字 172 个文件 / 2215 passed |
| 修改 | `docs/memory_multihop_handover.md` | 本节及状态行 |

### 11.2 与计划的三处偏差（含原因）

1. **两个薄壳替代 `SyncGraphAdapter`**。计划用 `GraphRetriever + SyncGraphAdapter` 直接吃异步引擎；但 `_hybrid_recall` 是同步方法、跑在事件循环里，`SyncGraphAdapter.search`（`graph_retriever.py:145-159`）检测到运行中的 loop 会返回 `[]`，记忆路径会永远空。改为一份 BFS（`FactGraphIndex.search`）+ 两个壳：`SqliteGraphChannel`（同步，产出 `RetrievedDoc`，给 `hybrid_rank`）与 `SqliteGraphEngine`（异步，产出事实记录，给 `GraphRetriever`）。
2. **引擎一律返回 `valid_at=None` / `invalid_at=None`**。`GraphRetriever.filter_valid`（`graph_query.py:194-233`）用 wall clock 和 `invalid_at` 比较，而 `MemoryFact` 的时间戳是**叙事时间**（`models/memory.py:251-257`），直接比会把有效事实误杀。状态过滤放回 store 层，由 `find_facts` 的 `DEFAULT_READ_STATUSES` 完成。
3. **通道 `min_hop` 默认 2，引擎 `min_hop` 为 1**。1 跳事实已由 `_fact_channel` 覆盖，通道再上报 1 跳会在 RRF 里把同一条事实算两次。

### 11.3 运行时行为

- 每回合（流式主路径与两个旧路径）在 `_ingest_to_graphiti` 之后 fire-and-forget 调 `_ingest_memory_facts`；异常只 `logger.warning`，不进入回合结果。任务挂在 `_pending_tasks` 上，`pause()` 会取消。
- 抽取默认走确定性 `DeterministicExtractor`（物品 / 战斗 / 战力 / 时间跳跃 / 移动）；`MEMORY_FACT_LLM_EXTRACT=1` 时才把 narrator 的 llm 传给管线。
- 事实落库后调 `invalidate_graph_index(campaign_id)`；没落库时靠 2 秒 TTL 兜底重建。
- 记忆召回走 `hybrid_rank` 的 graph 通道（默认记忆 `min_hop=2`）；知识召回在 Graphiti 不可用时由 `build_graph_channel` 回落到 SQLite 引擎。

### 11.4 验证

- 新增测试：**15 passed**（`test_sqlite_graph.py` 10 + `test_fact_ingest_hook.py` 5），2.52 秒。
- 全量后端：**2215 passed / 8 skipped / 10 warnings，68.81 秒**。首跑有 1 failed，是 `tests/scripts/test_readme_stats.py` 的测试文件数守卫（新增两个测试文件后 README 仍写 170）；改成 172 后该文件 6 passed，随后全量数字已同步到 README。
- `py_compile` 对 4 个改动文件通过。
- **未做**：真实剧本端到端（需要模型 key 和一次完整游玩才能看召回质量）；前端未改，未跑前端回归。

### 11.5 剩余风险 / 下一步

- 确定性抽取只覆盖 5 类事件，「谁救了谁」这类叙事关系必须开 `MEMORY_FACT_LLM_EXTRACT=1`；抽取质量是效果上限，遍历不是。
- `object` 是字面量时不建反向边，所以「气闸钥匙」这类物品不能作为多跳查询起点（测试已固化该行为）。
- 每回合多一次 SQLite 增量读 + 写事实，量级毫秒；事件很多时按 `DEFAULT_BATCH=40` 分回合消化。
- 后端无热重载，改完要重启 8000；前端「图谱服务未连接」提示本次未改，Neo4j 不可用时仍会出现（但已不代表关系召回不可用）。
