# prescription_agent_v1 平台接入说明

## 边界

`prescription_agent_v1` 是主治诊断完成后的独立流程，不属于八类辨证专家，不增加 `StageKey`，不修改现有八阶段状态机，也不把处方写入正式诊疗记录。V1 只用于内部测试。

平台当前需要登录才能确认实际 process key 和 node key，因此本次实现只提供本地后端、提示词与接线合同，不直接修改线上流程。接入人员登录后，应只读确认产生 `FINAL_ASSESSMENT` 的结束分支，再把该分支接入新流程。

## 固定流程

```mermaid
flowchart LR
    A["开始：CASE_STATE + FINAL_ASSESSMENT"] --> B["HTTP：prescription_candidate_search"]
    B --> C{"data.status == candidates"}
    C -- "否" --> N["结束：no_prescription"]
    C -- "是" --> L["受限 LLM：只选择候选 ID"]
    L --> F["HTTP：prescription_finalize"]
    F --> O{"data.status == prescribed_for_test"}
    O -- "否" --> N
    O -- "是" --> E["结束：只输出 data.prescription"]
```

节点变量建议：

- 开始节点输入：`CASE_STATE`、`FINAL_ASSESSMENT`。
- 候选 HTTP 完整响应：`PRESCRIPTION_CANDIDATE_RESULT`。
- LLM JSON 输出：`PRESCRIPTION_SELECTION`。
- 终审 HTTP 完整响应：`PRESCRIPTION_FINAL_RESULT`。
- 对外结果：仅 `PRESCRIPTION_FINAL_RESULT.data.prescription`；`meta` 只进入内部审计与调试。

## 条件节点

候选调用后：

- `code != 0`：按依赖错误结束，不进入 LLM。
- `data.status == "no_prescription"`：原样结束。
- `data.status == "candidates"`：进入受限 LLM。

终审调用后：

- 只有 `code == 0 && data.status == "prescribed_for_test"` 才能输出处方。
- 其他结果统一按 `no_prescription` 或脱敏依赖错误处理。

## LLM 节点

系统提示词使用 `doc/开方专家提示词.md`。必须启用严格 JSON 输出，不允许自由文本。LLM 只能复制候选返回中的 ID 和证据引用，不能输出药味、剂量、君臣佐使、用法或新方。

合法输出示例：

```json
{
  "graph_syndrome": "太阳伤寒证",
  "formula_code": "600110017",
  "path_id": "候选中已有的路径ID",
  "evidence_refs": ["候选中已有的证据引用"]
}
```

## 环境变量

部署前至少配置：

```dotenv
CMEAGENT_NEO4J_URI=neo4j://<只读图谱地址>:<端口>
CMEAGENT_NEO4J_USER=<只读账号>
CMEAGENT_NEO4J_PASSWORD=<只读口令>
CMEAGENT_NEO4J_DATABASE=neo4j
SIMILAR_CASE_URL=http://172.18.1.120:30117/api/symptom/match
```

不要把真实口令写入仓库、提示词或平台默认参数。建议在 Neo4j 侧使用只能读取目标数据库的专用账号。

## 验收

1. 健康检查 `GET /agent/service/api/knowledge/prescription/health` 返回 `code=0`。
2. 事件流先出现 `prescription_candidate_search` 的真实 `tool_call/tool_result`。
3. `no_prescription` 分支不调用 LLM 和终审工具。
4. 成功分支的 LLM JSON 只有四个允许字段。
5. 随后出现 `prescription_finalize` 的真实 `tool_call/tool_result`。
6. 展示层药味、剂量与君臣佐使逐项等于终审 HTTP 返回值，不读取 LLM 自由文本。
7. 任意篡改证候、方剂编号、路径 ID、证据引用，或在 selection 中加入 medicines/dosage，均被拒绝。
8. 所有成功结果都含 `usage_scope=internal_test_only` 和 `clinical_safety_evaluated=false`。

进入临床验证前，必须另行补齐过敏史、妊娠哺乳、合并用药、肝肾功能、毒性药物、相互作用规则和医生审核环节。
