"""Stable Chinese error envelopes; never echo request bodies or driver traces."""
MESSAGES={
    'ANSWER_INCOMPLETE':'已取得的相关列举事项尚未完整纳入回答，本次复检未完成。',
    'RELATION_UNSUPPORTED':'关系判断或待确认事项的前提未获原文支持，本次复检未完成。',
    'RELATION_UNCONFIRMED':'部分日期关系尚未确认；已核对的其他内容予以保留，不能视为完整复检。',
    'LOGIN_REQUIRED':'请先输入团队访问口令。','ACCESS_TOKEN_INVALID':'访问口令不正确，请重新输入。',
    'REQUEST_HEADER_REQUIRED':'请求缺少必要的操作标识，请从工作台重新操作。','ORIGIN_REJECTED':'请求来源不受信任，操作未执行。',
    'LOCAL_TOOL_ONLY':'此工具只允许本机业务服务使用。','AGENT_NOT_ENABLED':'该 Agent 尚未启用。',
    'QUESTION_NOT_ENABLED':'该问题尚未启用，请选择页面提供的问题。','CASE_QUESTION_MISMATCH':'此问题不适用于所选项目。',
    'INVALID_FILTER':'筛选条件无效，请检查年度、数量或分页。','INVALID_PAGINATION':'分页条件无效。',
    'PROJECT_NOT_FOUND':'未找到所选项目资料。','RUN_NOT_FOUND':'未找到该次复检记录。','DRAFT_NOT_FOUND':'未找到该草稿。',
    'DATASET_NOT_READY':'全量语料尚未就绪，请稍后重试。','STORAGE_UNAVAILABLE':'存储服务暂不可用，本次操作未完成，请重试。',
    'IDEMPOTENCY_CONFLICT':'同一请求已使用不同内容，请重新发起。','DRAFT_VERSION_CONFLICT':'草稿版本已变化，请重开核对后再保存。',
    'RUN_NOT_SAVEABLE':'该次复检尚未形成可保存的结果。','IMMUTABLE_DRAFT_FIELD':'不能修改草稿绑定的原始证据或运行信息。',
    'INVALID_DUE_DATE':'计划日期无效，请使用有效日期。','INVALID_DRAFT_QUESTION':'待确认问题为空或过长，请修改后保存。',
    'REQUEST_VALIDATION_ERROR':'请求格式不正确，请检查输入后重试。','HTTP_ERROR':'请求未完成，请检查操作入口。',
    'RUN_TIMEOUT':'本次复检超过100秒保护时限，已终止，可以重新发起。','INTERRUPTED':'运行已中断，本次复检未完成。',
    'AGENT_UNAVAILABLE':'业务 Agent 暂不可用，请检查服务后重试。','AGENT_FAILED':'业务 Agent 未完成本次复检。',
    'DSH_RUN_ERROR':'模型或工具调用失败，本次结果未通过核验。','DSH_RUN_MAX_TOKENS':'模型输出未完整结束，可以重新发起。',
    'ValueError':'结果或来源引用未通过核验，本次复检未完成。','ValidationError':'结果格式未通过核验，本次复检未完成。',
    'BUDGET_EXCEEDED':'本次MVP累计费用额度不足，已停止新增模型调用。',
    'SOURCE_MISMATCH':'结论中的来源、金额或单位未通过原文核验，本次复检未完成。',
    'INVALID_AGENT_OUTPUT':'业务 Agent 的结果格式未通过核验，本次复检未完成，可以重新发起。',
    'CORE_UNAVAILABLE':'证据检索服务暂不可用，本次复检未完成，请恢复服务后重试。',
    'LLM_TIMEOUT':'业务模型请求超时，本次复检未完成，可以重新发起。',
    'INGEST_INCOMPLETE':'所需语料尚未完成摄取，不能形成完整复检结论。',
    'NO_EVIDENCE':'未检索到可核验的原文依据，不能据此认定项目没有问题。',
    'DRAFT_WRITE_FAILED':'草稿保存未完成，请重新打开核对后再保存。',
    'VERSION_CONFLICT':'草稿版本已变化，请重开核对后再保存。',
    'AGENT_INTERRUPTED':'业务 Agent 运行已中断，本次复检未完成。',
    'MODEL_UNAVAILABLE':'指定业务模型暂不可用，请恢复模型服务后重试。',
    'MODEL_ROUND_LIMIT':'本次复检的模型调用次数已达上限，不能继续生成结果。',
    'TOOL_DENIED':'工具操作超出本次授权范围，未执行该操作。',
    'TOOL_BUDGET_EXCEEDED':'本次复检的工具调用次数已达上限，不能继续取证。',
    'PARTIAL_YEAR_COVERAGE':'所需年度的证据覆盖不完整，不能形成完整复检结论。',
    'INVALID_TOOL_INPUT':'工具请求格式不正确，未执行该操作。',
}
ALIASES={'DATASET_NOT_READY':'INGEST_INCOMPLETE','DRAFT_VERSION_CONFLICT':'VERSION_CONFLICT',
    'INTERRUPTED':'AGENT_INTERRUPTED'}
RETRYABLE={'STORAGE_UNAVAILABLE','RUN_TIMEOUT','AGENT_UNAVAILABLE','AGENT_FAILED','DSH_RUN_ERROR',
    'DSH_RUN_MAX_TOKENS','INVALID_AGENT_OUTPUT','CORE_UNAVAILABLE','LLM_TIMEOUT','INGEST_INCOMPLETE',
    'DRAFT_WRITE_FAILED','AGENT_INTERRUPTED','MODEL_UNAVAILABLE','PARTIAL_YEAR_COVERAGE'}


def error_payload(code,run_id=None):
    # Canonicalize at the boundary without rewriting persisted historical codes.
    code=ALIASES.get(code,code)
    if code not in MESSAGES:code='HTTP_ERROR'
    return {'code':code,'message_zh':MESSAGES[code],'retryable':code in RETRYABLE,'run_id':run_id}
