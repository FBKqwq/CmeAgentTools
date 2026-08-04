# diagnosis_agent 平台接入说明

## 当前范围

本实现基于 2026-07-31 只读核验的 Neo4j 图谱事实。诊断专家是问诊结束后的独立只读流程：不增加 `StageKey`，不修改 `agent_session_state`，不回写患者快照，也不重新进入患者问答节点。

图谱没有“疾病→证候”直接关系。当前唯一允许的诊断候选证据结构为：

```text
(疾病)-[:包含症状]->(症状)-[:四诊审证]->(证候)
```

查询先用患者标准症状、舌象和脉象值限制 `症状.name`，再对疾病—证候组合聚合去重，并使用服务端固定 `LIMIT`。`pair_ref` 表示本次快照下由两个图谱节点及共享症状证据生成的候选引用，不代表图谱原生关系。

## 两阶段流程

```mermaid
flowchart TD
    A["开始：CASE_STATE + SNAPSHOT_VERSION"] --> B["HTTP：病例与图谱证据检索"]
    B --> C["LLM：诊断专家完整性审计"]
    C --> D{"ROUTE_CODE"}
    D -- "REVIEW_EXPERT" --> E["子 Agent：单专家 diagnostic_review"]
    E --> F["追加 REVIEW_RESULTS；CASE_STATE 不变"]
    F --> C
    D -- "FINALIZE" --> G["HTTP：图谱终审重查"]
    G --> H{"data.status == confirmed"}
    H -- "是" --> I["结束：确切证候 + 确诊名"]
    H -- "否" --> J["结束：not_confirmed"]
    D -- "INSUFFICIENT" --> K["结束：证据不足，不回问患者"]
    D -- "SAFETY_STOP" --> L["结束：线下安全处置"]
```

## 平台变量

| 变量 | 来源 | 用途 |
|---|---|---|
| `CASE_STATE` | 问诊结束分支 | 不可变患者状态快照 |
| `SNAPSHOT_VERSION` | 状态工具或开始节点 | 防止证据与快照错配 |
| `DIAGNOSIS_EVIDENCE_RESULT` | 证据检索 HTTP 节点 | 相似病例、图谱候选、差异与缺口 |
| `REVIEW_RESULTS` | 子 Agent 聚合变量 | 只追加临时复核结果，不回写快照 |
| `REVIEW_ROUND` | 脚本/循环变量 | 控制最大复核轮次 |
| `ROUTE_CODE` | 诊断专家 `$.route_code` | 精确驱动 OR 节点 |
| `TARGET_EXPERTS` | 诊断专家 `$.target_experts` | 只允许一个目标专家 |
| `REVIEW_REQUEST` | 诊断专家 `$.review_request` | 子专家要回答的聚焦问题 |
| `DIAGNOSIS_SELECTION` | 诊断专家 `$.selection` | 传给图谱终审工具的候选引用 |
| `FINAL_DIAGNOSIS_RESULT` | 图谱终审 HTTP 节点 | 唯一可对外输出的最终诊断来源 |

## 不可变性实现要求

1. 诊断流程只读取问诊状态，不调用 `session_state_manager` 的任何变更操作。
2. `CASE_STATE` 从开始节点直连证据检索、诊断专家和子专家，不接受下游节点反向赋值。
3. `REVIEW_RESULTS` 使用独立数组；子专家返回值不得与 `CASE_STATE` 做 JSON merge。
4. 每轮比较 `SNAPSHOT_VERSION` 与证据工具回传版本；不一致立即 `INSUFFICIENT`。
5. 子专家节点启用诊断复核追加提示词，平台输出变量只抽取复核合同中的允许字段。
6. 后端同时计算完整 `CASE_STATE` 的 `snapshot_digest` 并绑定到 `pair_ref`；外部版本号相同但快照内容变化时，终审仍会拒绝旧候选。

## 后端工具

当前提供：

- `GET /agent/service/api/knowledge/diagnosis/health`
- `POST /agent/service/api/knowledge/diagnosis/evidence`
- `POST /agent/service/api/knowledge/diagnosis/finalize`

能力边界：

- 证据检索：输入只读 `case_state` 与 `snapshot_version`，返回脱敏相似病例摘要、共享症状桥图谱候选、八纲一致性信息、候选差异和证据缺口。
- 图谱终审：输入只读快照版本、诊断专家复制的节点 elementId/name、pair_ref、证据引用及只读 `REVIEW_RESULTS`，重新计算候选门控，再查询两个节点和当前患者症状桥，并返回图谱原文证候和确诊名。
- 健康检查：只探测 Neo4j 只读连接；相似病例依赖在每次证据检索中以 `matched/no_match/invalid_response/dependency_unavailable` 独立报告，不泄露连接详情。

两个业务工具都必须使用固定查询、参数化输入、只读账号、保守 `LIMIT` 和脱敏错误响应。终审工具不得接受模型新增的自由文本诊断。

## 终审门控

只有同时满足以下条件，平台才输出最终诊断：

1. 证据工具与终审工具的 `snapshot_version` 等于开始节点版本。
2. 终审返回 `code == 0` 且 `data.status == "confirmed"`。
3. 终审返回的证候、确诊名和共享症状桥是重新查询得到，不是回显模型输入。
4. 输出含 `clinical_review_required=true`。
5. 基础候选须满足八纲完整、至少两个共享患者症状、排序阈值与候选间隔。只有合规的 `diagnostic_review` 结果可以解决近分/并列候选，不能补救八纲缺失、弱图谱证据或八纲冲突。

其他情况统一结束为 `not_confirmed`、`insufficient`、`dependency_unavailable` 或 `safety_stop`，不得调用开方流程。

## 验收场景

1. 候选唯一且八纲一致：不调用子专家，直接终审确认。
2. 候选与八纲冲突：只调用八纲专家复核，快照版本不变。
3. 两个候选仅在脏腑病位不同：只调用脏腑专家分析诊断问题。
4. 缺口只能通过新问患者解决：结束为 `insufficient`，不进入患者问答节点。
5. 子专家返回非空 `state_delta` 或 `next_question`：拒绝越权字段，不回写状态。
6. 相似病例未命中但图谱证据充分：允许继续，保留未命中标记。
7. 图谱依赖失败：禁止模型使用相似病例或记忆生成最终名称。
8. 模型篡改任一候选名称、节点 elementId、pair_ref 或证据引用：终审返回 `not_confirmed`。
9. 达到复核上限仍有关键歧义：结束为 `insufficient`。
10. 出现未处置高风险：结束为 `safety_stop`，不进入终审或开方。
