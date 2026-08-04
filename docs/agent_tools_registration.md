# Agent Tools 内网注册说明

## 通用配置

- 类型：`HTTP`
- 方法：`POST`
- Content-Type：`application/json`
- 超时：`10000` 毫秒
- Base URL：`http://<工具服务内网IP>:19386`
- 工具启用后刷新缓存，并在对应 LLM 节点显式绑定。
- 工具结果是知识证据，不是最终诊断；不得根据单条 `evidence_strength >= 4` 直接宣布方向已明确。

## 1. etiology_classification

- 显示名：病因分类证据检索
- URL：`/agent/service/api/knowledge/etiology/classification`
- 描述：根据已经标准化并去重的患者症状检索候选病因、教材证据强度、舌脉和诱因线索；用于病因快速筛查，不直接输出最终病因结论。
- 默认参数 JSON：`{"symptom_list":"${symptom_list}"}`
- Property Schema：

```json
[
  {
    "name": "symptom_list",
    "type": "array",
    "description": "已经标准化、去重的患者症状列表，1至50项",
    "required": true
  }
]
```

## 2. etiology_theory

- 显示名：病因基本理论检索
- URL：`/agent/service/api/knowledge/etiology/theory`
- 描述：按病因名称查询定义、完整症状、舌脉、病机、治则和变证，用于验证候选病因是否符合完整理论标准；无候选病因时不要调用。
- 默认参数 JSON：`{"etiology_name":"${etiology_name}"}`
- Property Schema：

```json
[
  {
    "name": "etiology_name",
    "type": "string",
    "description": "待验证的标准病因名称，例如寒邪",
    "required": true
  }
]
```

## 3. etiology_differentiation

- 显示名：病因鉴别规则检索
- URL：`/agent/service/api/knowledge/etiology/differentiation`
- 描述：查询两个相似病因之间的鉴别要点、双方证据和关键追问；仅在候选病因难以区分时调用，不用于单一病因理论查询。
- 默认参数 JSON：`{"etiology_a":"${etiology_a}","etiology_b":"${etiology_b}"}`
- Property Schema：

```json
[
  {
    "name": "etiology_a",
    "type": "string",
    "description": "第一个标准病因名称",
    "required": true
  },
  {
    "name": "etiology_b",
    "type": "string",
    "description": "第二个且与第一个不同的标准病因名称",
    "required": true
  }
]
```

## 4. qixue_classification

- 显示名：气血津液分类证据检索
- URL：`/agent/service/api/knowledge/qixue/classification`
- 描述：根据标准化症状检索气、血、津液相关候选病理因素、教材证据强度和舌脉特征；数据来自 qixue_symptom_mapping，不直接形成证型结论。
- 默认参数 JSON：`{"symptom_list":"${symptom_list}"}`
- Property Schema：

```json
[
  {
    "name": "symptom_list",
    "type": "array",
    "description": "已经标准化、去重的患者症状列表，1至50项",
    "required": true
  }
]
```

## 5. qixue_theory

- 显示名：气血津液基本理论检索
- URL：`/agent/service/api/knowledge/qixue/theory`
- 描述：按病理因素名称查询定义、完整症状、舌脉、病机和常见证型，用于验证分类工具召回的气血津液候选因素。
- 默认参数 JSON：`{"factor_name":"${factor_name}"}`
- Property Schema：

```json
[
  {
    "name": "factor_name",
    "type": "string",
    "description": "待验证的标准病理因素名称，例如气虚或血瘀",
    "required": true
  }
]
```

## 6. qixue_differentiation

- 显示名：气血津液鉴别规则检索
- URL：`/agent/service/api/knowledge/qixue/differentiation`
- 描述：查询两个相似气血津液病理因素的鉴别要点、双方证据与关键追问；仅在候选因素难以区分时调用。
- 默认参数 JSON：`{"factor_a":"${factor_a}","factor_b":"${factor_b}"}`
- Property Schema：

```json
[
  {
    "name": "factor_a",
    "type": "string",
    "description": "第一个标准病理因素名称",
    "required": true
  },
  {
    "name": "factor_b",
    "type": "string",
    "description": "第二个且与第一个不同的标准病理因素名称",
    "required": true
  }
]
```

## AgentDesign Step 2：三个专家工具

脏腑、经络和六经工具均读取只读数据库。经络映射表采用“一条症状证据一行”的结构，工具会按经络分组并在 `evidence_records` 中保留每条原始记录、评分与来源。经络理论表和鉴别表没有数值评分或独立来源字段，因此对应结果保持 `evidence_strength=null`、`source=null`，不得补造评分或来源。

## 7. zangfu_symptom_mapping

- 显示名：脏腑症状映射证据检索
- URL：`/agent/service/api/knowledge/zangfu/symptom-mapping`
- 描述：根据标准化症状检索脏腑证候候选、舌脉与数据库证据强度；只提供辨证证据，不直接确定病位或证型。
- 默认参数 JSON：`{"symptom_list":"${symptom_list}"}`
- Property Schema：

```json
[
  {
    "name": "symptom_list",
    "type": "array",
    "description": "已经标准化、去重的患者症状列表，1至50项",
    "required": true
  }
]
```

## 8. zangfu_theory

- 显示名：脏腑基本理论检索
- URL：`/agent/service/api/knowledge/zangfu/theory`
- 描述：按标准脏腑证候名称精确查询定义、完整症状、舌脉、病机与常见证候；输入心、肝、脾、肺、肾等标准脏腑名时返回该脏腑下的细分证候，用于验证症状映射召回的候选。
- 默认参数 JSON：`{"zangfu_name":"${zangfu_name}"}`
- Property Schema：

```json
[
  {
    "name": "zangfu_name",
    "type": "string",
    "description": "待验证的标准脏腑证候名称，例如心气虚",
    "required": true
  }
]
```

## 9. zangfu_differentiation

- 显示名：脏腑证候鉴别规则检索
- URL：`/agent/service/api/knowledge/zangfu/differentiation`
- 描述：查询两个相似脏腑证候之间的鉴别要点、双方证据和关键追问；支持正向或反向输入。
- 默认参数 JSON：`{"zangfu_a":"${zangfu_a}","zangfu_b":"${zangfu_b}"}`
- Property Schema：

```json
[
  {
    "name": "zangfu_a",
    "type": "string",
    "description": "第一个标准脏腑证候名称",
    "required": true
  },
  {
    "name": "zangfu_b",
    "type": "string",
    "description": "第二个且与第一个不同的标准脏腑证候名称",
    "required": true
  }
]
```

## 10. jingluo_symptom_mapping

- 显示名：经络症状映射证据检索
- URL：`/agent/service/api/knowledge/jingluo/symptom-mapping`
- 描述：根据标准化症状检索经络候选；按经络聚合命中的数据库记录，返回匹配方式、原始证据评分、来源文本和记录 ID，用于循经定位初筛，不直接确定经络病位。
- 默认参数 JSON：`{"symptom_list":"${symptom_list}"}`
- Property Schema：

```json
[
  {
    "name": "symptom_list",
    "type": "array",
    "description": "已经标准化、去重的患者症状列表，1至50项",
    "required": true
  }
]
```

## 11. jingluo_theory

- 显示名：经络基本理论检索
- URL：`/agent/service/api/knowledge/jingluo/theory`
- 描述：按经络名称查询数据库中的循行、所属脏腑、核心特征、是动病、所生病及心血管联系；支持十二正经的常用简称。理论表没有数值证据评分。
- 默认参数 JSON：`{"jingluo_name":"${jingluo_name}"}`
- Property Schema：

```json
[
  {
    "name": "jingluo_name",
    "type": "string",
    "description": "经络全称或受支持的简称，例如手少阴心经或心经",
    "required": true
  }
]
```

## 12. jingluo_differentiation

- 显示名：经络鉴别证据检索
- URL：`/agent/service/api/knowledge/jingluo/differentiation`
- 描述：查询数据库中两个经络的鉴别要点、适用场景和关键追问；支持正向、反向及十二正经常用简称。仅返回已有规则，不派生双方证据或数值评分。
- 默认参数 JSON：`{"jingluo_a":"${jingluo_a}","jingluo_b":"${jingluo_b}"}`
- Property Schema：

```json
[
  {
    "name": "jingluo_a",
    "type": "string",
    "description": "第一个经络全称或受支持的简称",
    "required": true
  },
  {
    "name": "jingluo_b",
    "type": "string",
    "description": "第二个且与第一个不同的经络名称",
    "required": true
  }
]
```

## 13. liujing_symptom_mapping

- 显示名：六经症状映射证据检索
- URL：`/agent/service/api/knowledge/liujing/symptom-mapping`
- 描述：根据标准化症状检索六经证候候选、舌脉和数据库证据强度；用于六经辨证初筛，不直接确定六经病证。
- 默认参数 JSON：`{"symptom_list":"${symptom_list}"}`
- Property Schema：

```json
[
  {
    "name": "symptom_list",
    "type": "array",
    "description": "已经标准化、去重的患者症状列表，1至50项",
    "required": true
  }
]
```

## 14. liujing_theory

- 显示名：六经基本理论检索
- URL：`/agent/service/api/knowledge/liujing/theory`
- 描述：按标准六经证候名称精确查询定义、核心症状、舌脉、提纲证和传变路径；输入太阳、阳明、少阳、太阴、少阴、厥阴或相应“病”名时返回该纲下的细分证候。
- 默认参数 JSON：`{"liujing_name":"${liujing_name}"}`
- Property Schema：

```json
[
  {
    "name": "liujing_name",
    "type": "string",
    "description": "待验证的标准六经证候名称，例如太阳伤寒或少阴寒化",
    "required": true
  }
]
```

## 15. liujing_differentiation

- 显示名：六经证候鉴别规则检索
- URL：`/agent/service/api/knowledge/liujing/differentiation`
- 描述：查询两个相似六经证候的鉴别要点、双方证据和关键追问；支持正向或反向输入。
- 默认参数 JSON：`{"liujing_a":"${liujing_a}","liujing_b":"${liujing_b}"}`
- Property Schema：

```json
[
  {
    "name": "liujing_a",
    "type": "string",
    "description": "第一个标准六经证候名称",
    "required": true
  },
  {
    "name": "liujing_b",
    "type": "string",
    "description": "第二个且与第一个不同的标准六经证候名称",
    "required": true
  }
]
```

## AgentDesign Step 3：卫气营血与三焦症状映射工具

卫气营血与三焦映射表均采用“一条症状证据一行”的结构。接口按领域阶段和 `subtype` 分组，返回匹配方式、命中数量、数据库原始评分、来源文本和记录 ID。聚合后的 `evidence_strength` 取已命中数据库记录的最高分，仅表示知识证据权重，不是诊断概率。

## 16. wqyx_symptom_mapping

- 显示名：卫气营血症状映射证据检索
- URL：`/agent/service/api/knowledge/weiqiyingxue/symptom-mapping`
- 描述：根据标准化症状检索卫分、气分、营分、血分及其细分候选，返回命中症状、匹配方式、数据库证据强度、原始记录与来源；用于阶段初筛和匹配度计算，不直接确定卫气营血阶段。
- 默认参数 JSON：`{"symptom_list":"${symptom_list}"}`
- Property Schema：

```json
[
  {
    "name": "symptom_list",
    "type": "array",
    "description": "已经标准化、去重的患者症状列表，1至50项，可包含舌象和脉象描述",
    "required": true
  }
]
```

## 17. sj_symptom_mapping

- 显示名：三焦症状映射证据检索
- URL：`/agent/service/api/knowledge/sanjiao/symptom-mapping`
- 描述：根据标准化症状检索上焦、中焦、下焦及其细分候选，返回命中症状、匹配方式、数据库证据强度、原始记录与来源；用于三焦病位初筛和匹配度计算，不直接确定三焦证候。
- 默认参数 JSON：`{"symptom_list":"${symptom_list}"}`
- Property Schema：

```json
[
  {
    "name": "symptom_list",
    "type": "array",
    "description": "已经标准化、去重的患者症状列表，1至50项，可包含舌象和脉象描述",
    "required": true
  }
]
```

## 18. session_state_manager

- 显示名：会话状态维护
- URL：`/agent/service/api/session/state`
- 额外 Header：当前部署不配置；仅当服务端显式设置 `CMEAGENT_STATE_TOOL_TOKEN` 时，才发送 `X-CmeAgent-Tool-Token: <相同令牌>`。
- 描述：按平台会话实例维护患者快照、八类辨证阶段、两阶段问答、阶段提交检查点、主治路由/准入历史、专家原始结果引用和版本号；进入阶段前读取，提问、回答、路由、准入或阶段状态变化后立即写入，不负责生成诊断。
- 默认参数 JSON：`{"operation":"${operation}","session_id":"${session_id}","request_id":"${request_id}","expected_version":"${expected_version}","payload":"${payload}"}`
- `session_id` 必须传当前流程的 `PM_INSTANCE_ID`。建议在 LLM 节点输入变量中把 `PM_INSTANCE_ID` 映射为 `session_id`，并在系统提示词中明确禁止自行编造。
- Property Schema：

```json
[
  {
    "name": "operation",
    "type": "string",
    "enum": [
      "initialize",
      "get",
      "update_patient",
      "update_stage",
      "rollback_stage",
      "update_orchestration",
      "record_question",
      "record_answer",
      "close_session"
    ],
    "description": "状态操作类型；进入阶段先 get，再基于返回 version 执行变更",
    "required": true
  },
  {
    "name": "session_id",
    "type": "string",
    "description": "当前平台多轮会话的 PM_INSTANCE_ID",
    "required": true
  },
  {
    "name": "request_id",
    "type": "string",
    "description": "变更操作的唯一幂等 ID；get 可不传",
    "required": false
  },
  {
    "name": "expected_version",
    "type": "integer",
    "description": "最近一次 get 或变更结果中的 version；get 和首次 initialize 可不传",
    "required": false
  },
  {
    "name": "payload",
    "type": "object",
    "description": "操作参数对象；get 不传，其他操作按下方合同传入",
    "required": false
  }
]
```

操作顺序与关键 payload：

1. `initialize`：`{"patient":{...},"stages":[{"stage_key":"bagang","question_limit":4},...]}`，必须完整配置八个阶段。
2. `get`：不传 `payload`，读取最新状态和 `version`。
3. `update_patient`：`{"patient_patch":{"chief_complaint":"...","age":30,"gender":"女"}}`。
4. `record_question`：`{"stage_key":"bagang","question":"是否恶寒？"}`；保存返回的 `question_no`。
5. `record_answer`：`{"stage_key":"bagang","question_no":1,"answer":"...","result":{...}}`。
6. `update_orchestration`：保存主治编排运行态。示例：

   ```json
   {
     "round": 2,
     "no_progress_count": 0,
     "candidate_experts": ["zangfu", "jingluo"],
     "review_request": {
       "type": "cross_expert_conflict",
       "experts": ["zangfu", "jingluo"]
     },
     "expert_result_ref": {
       "result_id": "expert-result-002",
       "agent": "zangfu",
       "process_instance_id": "sub-process-002",
       "storage_uri": "mysql://expert_result/expert-result-002"
     },
     "route_decision": {
       "decision_id": "route-002",
       "round": 2,
       "route_code": "CALL_EXPERT",
       "target_experts": ["zangfu"],
       "candidate_experts": ["zangfu", "jingluo"],
       "reason": "病位未明，脏腑证据价值最高",
       "evidence_refs": ["patient.standardized_symptoms"]
     },
     "admission_decision": {
       "decision_id": "admission-002",
       "action": "COMMIT",
       "stage_key": "zangfu",
       "expert_result_id": "expert-result-002",
       "reason": "结构、证据与共享快照一致",
       "conflicts": [],
       "uncertainty": []
     }
   }
   ```

   `route_history`、`admission_history` 和 `review_history` 由服务端追加；专家正文应保存在外部持久化位置，快照只保存 `expert_result_refs`。
7. `update_stage`：`{"stage_key":"bagang","status":"completed","is_clear":true,"conclusion":{...},"expert_result_id":"expert-result-001"}`。每次 `completed` 前，服务端自动保存阶段检查点；若提供 `expert_result_id`，该引用必须已通过 `update_orchestration` 登记。八纲明确结论必须包含 `surface_interior`、`cold_heat`、`deficiency_excess`、`yin_yang`。
8. `rollback_stage`：`{"stage_key":"bagang","reason":"跨专家冲突复核不通过","expected_commit_no":1}`；仅撤销最近一次尚未撤销的提交，恢复提交前的真实阶段状态并保留回滚审计，不会用 `blocked` 代替回滚。
9. `close_session`：终态可取 `completed`、`partial`、`insufficient`、`safety_stopped`、`failed`、`cancelled`。除 `completed` 外必须提供 `reason`，例如 `{"status":"safety_stopped","reason":"发现明确高风险征象"}`。

除 `get` 和首次 `initialize` 外，所有写操作（包括 `rollback_stage`、`update_orchestration`）都必须携带唯一 `request_id` 和最近一次读取到的 `expected_version`。出现 HTTP 409 时不得盲目重试写入；先执行 `get` 取得最新 `version`，合并上下文后使用新的 `request_id` 再提交。相同 `request_id` 的自动重试不会重复增加提问、路由历史或回滚次数。

## 注册后核验

1. 对二十二个 POST URL 分别执行正常、无命中、参数错误和超时测试。
2. 启用工具并刷新平台工具缓存。
3. 病因子 Agent 绑定三个 `etiology_*` 工具，气血津液子 Agent 绑定三个 `qixue_*` 工具。
4. 脏腑专家绑定三个 `zangfu_*` 工具，经络专家绑定三个 `jingluo_*` 工具，六经专家绑定三个 `liujing_*` 工具。
5. 卫气营血专家只绑定 `wqyx_symptom_mapping`，三焦专家只绑定 `sj_symptom_mapping`。
6. 需要维护共享状态的主协调节点和专家节点绑定 `session_state_manager`；每轮开始先读取，路由/准入后更新编排状态，提问前后分别记录问题与回答，阶段结束后更新状态。
7. 从 Agent 事件流确认出现真实的 `tool_call` 和 `tool_result`，并确认同一 `PM_INSTANCE_ID` 在多轮对话中读取到相同状态。
8. 独立诊断专家绑定 `diagnosis_evidence_search` 和 `diagnosis_finalize`；八类辨证专家不得绑定终审工具，诊断子专家复核不得调用任何会写患者状态的操作。

## 19. prescription_candidate_search

- 显示名：个性化开方候选检索
- URL：`/agent/service/api/knowledge/prescription/candidates`
- 超时：`10000` 毫秒
- 绑定范围：仅绑定独立的 `prescription_agent_v1`，不得绑定八类辨证专家或现有主治诊断节点。
- 描述：在主治诊断完成后，根据完整患者状态与主治诊断，从 Neo4j 固定的“证候→病机→治法→方剂”路径检索、去重并评分。返回受限证候、方剂编号、路径 ID 和证据引用，不返回药味或剂量。证据不足、专家冲突、候选并列时直接返回 `no_prescription`。
- 默认参数 JSON：`{"case_state":"${case_state}","diagnosis":"${diagnosis}"}`
- Property Schema：

```json
[
  {
    "name": "case_state",
    "type": "object",
    "description": "患者完整状态快照，包含标准症状、舌脉、八类专家阶段结论、风险和冲突状态",
    "required": true
  },
  {
    "name": "diagnosis",
    "type": "object",
    "description": "主治专家 FINAL_ASSESSMENT；应包含 conclusion_status 和首选证候",
    "required": true
  }
]
```

## 20. prescription_finalize

- 显示名：个性化开方终审
- URL：`/agent/service/api/knowledge/prescription/finalize`
- 超时：`10000` 毫秒
- 绑定范围：仅绑定独立的 `prescription_agent_v1`。
- 描述：接收受限 LLM 从本次候选中选择的证候、方剂编号、路径 ID 和证据引用，重新执行候选检索并再次查询 Neo4j 方剂详情。选择越界、证据无效、分数不足、药味剂量不完整或候选不可区分时返回 `no_prescription`。最终药味、剂量和君臣佐使只能来自该接口。
- 默认参数 JSON：`{"case_state":"${case_state}","diagnosis":"${diagnosis}","selection":"${selection}"}`
- Property Schema：

```json
[
  {
    "name": "case_state",
    "type": "object",
    "description": "与候选检索完全相同的患者完整状态快照",
    "required": true
  },
  {
    "name": "diagnosis",
    "type": "object",
    "description": "与候选检索完全相同的主治诊断",
    "required": true
  },
  {
    "name": "selection",
    "type": "object",
    "description": "仅允许 graph_syndrome、formula_code、path_id、evidence_refs 四个字段；严禁传药味或剂量",
    "required": true
  }
]
```

开方 Agent 的节点接线、条件表达式和验收步骤见 `docs/prescription_agent_v1_workflow.md`。平台事件流必须依次出现两个真实 HTTP 工具调用，最终展示层只读取终审响应的 `data.prescription`；不得使用 LLM 文本拼出处方。

## 21. diagnosis_evidence_search

- 显示名：诊断病例与图谱证据检索
- URL：`/agent/service/api/knowledge/diagnosis/evidence`
- 超时：`10000` 毫秒
- 绑定范围：只绑定问诊结束后的独立诊断专家，不绑定八类辨证专家、主治问诊节点或开方专家。
- 描述：读取不可变患者状态快照，查询脱敏相似病例，并使用患者标准症状、舌象和脉象值限制图谱症状节点；沿固定的“疾病-包含症状->症状-四诊审证->证候”两跳路径聚合诊断候选。返回真实疾病/证候节点、共享症状证据、八纲一致性、候选差异、pair_ref 和证据缺口。相似病例仅作佐证，排序分不是诊断概率；无图谱桥接命中时返回 insufficient。
- 默认参数 JSON：`{"case_state":"${CASE_STATE}","snapshot_version":"${SNAPSHOT_VERSION}"}`
- Property Schema：

```json
[
  {
    "name": "case_state",
    "type": "object",
    "description": "问诊结束时的完整患者状态快照；诊断流程只读，不得修改或合并子专家结果",
    "required": true
  },
  {
    "name": "snapshot_version",
    "type": "string",
    "description": "快照版本号或稳定摘要；诊断全流程必须保持一致",
    "required": true
  }
]
```

## 22. diagnosis_finalize

- 显示名：诊断图谱终审
- URL：`/agent/service/api/knowledge/diagnosis/finalize`
- 超时：`10000` 毫秒
- 绑定范围：只绑定独立诊断专家的 `FINALIZE` 分支，不绑定子专家或开方专家。
- 描述：接收诊断专家从本次图谱候选中逐字复制的疾病/证候 elementId 与 name、pair_ref 和证据引用，重新查询两个真实节点及当前患者共享症状桥。节点、名称、pair_ref、快照症状桥、八纲或证据引用不一致时返回 not_confirmed。该工具不会修改患者快照，也不会返回方剂信息。
- 默认参数 JSON：`{"case_state":"${CASE_STATE}","snapshot_version":"${SNAPSHOT_VERSION}","selection":"${DIAGNOSIS_SELECTION}","review_results":"${REVIEW_RESULTS}"}`
- Property Schema：

```json
[
  {
    "name": "case_state",
    "type": "object",
    "description": "必须与证据检索完全相同的不可变患者状态快照",
    "required": true
  },
  {
    "name": "snapshot_version",
    "type": "string",
    "description": "必须与证据检索完全相同的快照版本号或稳定摘要",
    "required": true
  },
  {
    "name": "selection",
    "type": "object",
    "description": "只允许 syndrome_element_id、syndrome_name、diagnosis_element_id、diagnosis_name、pair_ref、evidence_refs；禁止附加关系、患者事实或 state_delta",
    "required": true
  },
  {
    "name": "review_results",
    "type": "array",
    "description": "诊断子专家只读复核结果；无复核时为空数组。只有 mode=diagnostic_review、state_delta={}、next_question=null 且证据完整的结果可帮助区分近分候选",
    "required": true
  }
]
```

诊断专家的接线、子专家只读复核合同和验收场景见 `docs/diagnosis_agent_workflow.md`，系统提示词见 `doc/诊断专家提示词.md`。只有终审响应满足 `code=0 && data.status=confirmed` 时，展示层才读取 `data.exact_syndrome` 和 `data.confirmed_diagnosis`；不得读取 LLM 自由文本作为最终诊断。
