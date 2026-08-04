# agent_Toools

Python Agent 工具后端，供平台工具注册与本地联调。

## 环境

- Conda 环境：`CmeAgent`
- Conda：`E:\Python\Anaconda\condabin\conda.bat`

```powershell
& 'E:\Python\Anaconda\condabin\conda.bat' run -n CmeAgent pip install -r requirements.txt
copy .env.example .env
# 编辑 .env，填写 CMEAGENT_DB_PASSWORD 等；状态工具默认不使用令牌
# 首次启用会话状态工具时，以数据库管理员身份执行 migrations/001_create_agent_session_state.sql
& 'E:\Python\Anaconda\condabin\conda.bat' run -n CmeAgent python run.py
```

默认地址：`http://127.0.0.1:19386`  
文档：`http://127.0.0.1:19386/docs`

> 内网 Agent 平台注册时必须使用平台服务器能够访问的局域网地址，不能填写 `127.0.0.1`。

## 与 Java 对齐的路径（前缀 `/agent/service`）

| 方法 | 路径 | 对应 Java |
|------|------|-----------|
| POST | `/api/knowledge/reason` | `ReasonChain.reason` |
| POST | `/api/knowledge/baGang/theory` | `BaGangSelect.getTheory` |
| POST | `/api/knowledge/baGang/symptom-mapping` | `BaGangSelect.getSymptomMapping` |
| POST | `/api/knowledge/baGang/differentiation` | `BaGangSelect.getDifferentiation` |
| POST | `/api/knowledge/baGang/transformation` | `BaGangSelect.getTransformation` |
| POST | `/api/knowledge/etiology/classification` | 病因分类证据检索 |
| POST | `/api/knowledge/etiology/theory` | 病因基本理论检索 |
| POST | `/api/knowledge/etiology/differentiation` | 病因鉴别规则检索 |
| POST | `/api/knowledge/qixue/classification` | 气血津液分类证据检索 |
| POST | `/api/knowledge/qixue/theory` | 气血津液基本理论检索 |
| POST | `/api/knowledge/qixue/differentiation` | 气血津液鉴别规则检索 |
| POST | `/api/knowledge/zangfu/symptom-mapping` | 脏腑症状映射证据检索 |
| POST | `/api/knowledge/zangfu/theory` | 脏腑基本理论检索 |
| POST | `/api/knowledge/zangfu/differentiation` | 脏腑鉴别规则检索 |
| POST | `/api/knowledge/jingluo/symptom-mapping` | 经络症状映射证据检索 |
| POST | `/api/knowledge/jingluo/theory` | 经络基本理论检索 |
| POST | `/api/knowledge/jingluo/differentiation` | 经络鉴别规则检索 |
| POST | `/api/knowledge/liujing/symptom-mapping` | 六经症状映射证据检索 |
| POST | `/api/knowledge/liujing/theory` | 六经基本理论检索 |
| POST | `/api/knowledge/liujing/differentiation` | 六经鉴别规则检索 |
| POST | `/api/knowledge/weiqiyingxue/symptom-mapping` | 卫气营血症状映射证据检索 |
| POST | `/api/knowledge/sanjiao/symptom-mapping` | 三焦症状映射证据检索 |
| POST | `/api/knowledge/diagnosis/evidence` | 诊断病例与疾病-症状-证候图谱证据检索 |
| POST | `/api/knowledge/diagnosis/finalize` | 诊断图谱终审（重查节点与共享症状桥） |
| GET | `/api/knowledge/diagnosis/health` | 诊断 Neo4j 只读连接健康检查 |
| POST | `/api/knowledge/prescription/candidates` | 个性化开方候选检索（只返回图谱 ID 与证据） |
| POST | `/api/knowledge/prescription/finalize` | 个性化开方终审（重新查询图谱并返回规范原方） |
| GET | `/api/knowledge/prescription/health` | Neo4j 只读连接健康检查 |
| POST | `/api/session/state` | 会话状态初始化、读取与事务化维护 |
| GET | `/api/patient/select` | `PatientSelect.select` |
| POST | `/api/patient/create` | `PatientUpdate.create` |
| POST | `/api/patient/delete` | `PatientUpdate.delete` |
| POST | `/api/patient/inite` | `PatientInited.initPatient` |
| GET | `/api/consultation/select` | `ConsultationSelect.select` |
| GET | `/api/consultation/selectExpert` | `ConsultationSelect.selectExpert` |
| POST | `/api/consultation/update` | `ConsultationUpdate.update` |
| POST | `/api/diagnosis/update` | `DiagnosisUpdate.update` |
| POST | `/api/compare/diagnosis` | `CompareDiagnosis.compareDiagnosis` |
| GET | `/api/records/select` | `RecordSelect.select` |
| GET | `/api/config/select` | `ConfigSelect.select` |

## 示例

```powershell
# 八纲鉴别（对齐 Java BaGangSelect.getDifferentiation）
curl -X POST "http://127.0.0.1:19386/agent/service/api/knowledge/baGang/differentiation" `
  -H "Content-Type: application/json" `
  -d "{\"dimensions\":[\"寒热\"]}"
```

```powershell
# 病因分类证据检索
curl -X POST "http://127.0.0.1:19386/agent/service/api/knowledge/etiology/classification" `
  -H "Content-Type: application/json" `
  -d '{"symptom_list":["头痛","无汗"]}'
```

## 内网工具注册

二十二个 POST 工具的名称、描述、Property Schema、请求体和超时配置见
[`docs/agent_tools_registration.md`](docs/agent_tools_registration.md)。

## 说明

- 数据库表名按 Java SQL 映射实现；若线上表结构不一致，需按实际库调整 `app/services/*.py`。
- LLM Key、数据库密码请放在 `.env`，不要写入代码。
- 知识查询优先使用 `CMEAGENT_KNOWLEDGE_DB_*` 独立只读账号；未配置时兼容回退到通用数据库连接。
- 开方 Agent 通过 `CMEAGENT_NEO4J_*` 使用独立 Neo4j 只读账号，并以 `SIMILAR_CASE_URL` 接入相似医案；账号口令不得写入代码或平台提示词。
- 诊断专家复用同一 Neo4j 只读层，但只查询固定的 `(疾病)-[:包含症状]->(症状)-[:四诊审证]->(证候)` 证据桥。图谱不存在疾病到证候的直接关系，响应中的 `pair_ref` 不是原生关系 ID。
- `diagnosis_evidence_search` 只返回图谱真实节点、患者共享症状桥、八纲一致性、候选差异和脱敏病例摘要；相似病例不能代替图谱候选。`diagnosis_finalize` 使用节点 elementId/name、`pair_ref` 和证据引用重查图谱，篡改或快照变化时返回 `not_confirmed`。
- `prescription_candidate_search` 不返回药味和剂量；`prescription_finalize` 会重新查询图谱，只有它的 `prescription` 字段可作为内部测试处方。V1 固定标记 `usage_scope=internal_test_only`、`clinical_safety_evaluated=false`。
- `evidence_strength` 是数据库知识记录权重，不代表患者病因已经明确；匹配置信度通过独立字段返回。
- 经络三个工具已读取 `jingluo_symptom_mapping`、`jingluo_theory`、`jingluo_differentiation`。映射结果保留每条数据库记录的评分与来源；理论和鉴别表没有数值评分字段时保持 `evidence_strength=null`，不得补造评分。
- `wqyx_symptom_mapping` 读取 `weiqiyingxue_symptom_mapping`，按“卫分/气分/营分/血分 + subtype”聚合命中症状并保留原始证据记录。
- `sj_symptom_mapping` 读取 `sanjiao_symptom_mapping`，按“上焦/中焦/下焦 + subtype”聚合命中症状并保留原始证据记录。
- `session_state_manager` 使用 `PM_INSTANCE_ID` 隔离会话状态；除读取和首次初始化外，变更必须携带 `request_id` 与 `expected_version`。`CMEAGENT_STATE_TOOL_TOKEN` 留空时不校验 Header；仅在显式配置令牌后，平台才需要发送相同的 `X-CmeAgent-Tool-Token`。
- 主治编排状态通过 `update_orchestration` 保存轮次、无进展次数、候选专家、冲突复核、`route_history`、`admission_history` 和专家原始结果引用；原始结果正文保存在引用指向的位置，不直接写入快照。
- 阶段 `completed` 时自动保存提交前检查点；`rollback_stage` 恢复最近一次提交前的真实状态并保留审计。关闭终态支持 `completed`、`partial`、`insufficient`、`safety_stopped`、`failed`、`cancelled`。
- 会话状态保存在 `agent_session_state`，操作审计保存在 `agent_session_state_event`；不复用消息 `session` 表，也不会在服务启动时自动建表。
- Java 默认端口 `19385`，本服务默认 `19386`，避免冲突。
