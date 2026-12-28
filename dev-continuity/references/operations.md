# 操作参考

用 `recall --brief` 首次读取当前页，再固定修订翻页。首屏可在身份匹配的负责人日志末尾最多 1 MiB 内查找保存后的请求。pending_request 表示未找到对应最终答复，newer_turn 表示有答复。压缩前可保留尚未答复的请求时间。两者只给时间和核对提示，不输出聊天正文，不代替用户授权，不自动写入。日志不可用、分段或内容超出范围时可能没有提示，仍须核对最新指示。固定修订和历史查询不重复扫描。

日常恢复优先用 `recall --brief`，按 `next_offset` 翻页至关键项读完。页外编号改用 `critical_outside_page_count` 和 `remaining_critical_count`，查询只覆盖命中项。省略 --brief 可查完整编号。focus 依次取 progress.focus、progress.active、批次范围，仅用于定位。先核最新用户指示与入口，暂停、入口不匹配或历史视图均不执行旧 next。

`verify` 的 integrity_ok 仅反映当前检查点、依赖和来源检查。分别看 resume、history 和 new_handoff_ready。旧 ok 与退出码仍保守处理。历史出现 bytes_verified_invalid_utf8 时保留原件，沿修正入口读回。格式 9 总上限 24 MiB，单块 48 KiB，单次输入文件 96 KiB。容量数字不是 token。

后台事件先在 events 独立保存最小回执，再短暂重试共享状态。回执只证明事件发生，详细样本留在 runtime。Windows 新建 hook.lock 随进程退出释放。旧锁或其他平台若持续占用，安全节点核持有进程与最新回执，不凭文件年龄删锁，不动 write.lock。后台异常先核最近记录与新指示，只补缺失的实质变化。压缩后要新建格式 9 交接，若迁移决定早于最近压缩回执，核对最新授权与范围后更新 continuation 和真实 at。已预约交接沿原规则完成。

1.10.0：格式9的首次迁移、权威入口绑定和阶段确认见[格式9迁移](memory.md#格式9迁移与恢复入口)。下面的48 KiB/95%限制仅适用于旧格式；安装不自动迁移项目，在途预约沿原规则。export-v7也可检查格式9，但必须完整满足旧版容量和历史兼容。

以下命令使用当前环境中本 Skill 的绝对脚本路径；Windows 统一使用 `py -3 -X utf8`；其他平台使用可用的 Python 3。`PROJECT` 是真实工作目录，`TASK` 是稳定任务标识，`SESSION` 是当前真实对话 ID。不要把示例字样作为实际 ID。

## 检查点

将以下结构写入项目内一个临时 JSON 输入文件，复用现有项目文档的链接。全局规则与 Skill 不保存项目正文；每个项目/任务的机器记录在 `.dev-continuity/TASK/`，不自动提交或修改 gitignore。

```json
{
  "goal": "用户最终目标",
  "acceptance": ["可观察的完成标准"],
  "batch": {"id":"当前有限批次", "scope":"本批处理的有限问题", "done_when":"可判定的批次完成条件"},
  "progress": {"done": [], "active": "当前工作", "remaining": []},
  "decisions": [],
  "preserve": [],
  "operations": [],
  "evidence": [],
  "next": ["下一项具体动作及成功条件"],
  "blockers": [],
  "files": [],
  "sources": []
}
```

`operations` 条目：`{"id":"稳定操作ID","state":"STARTED_UNKNOWN","receipt":"脱敏证据路径或尚无回执","retry":"先查询结果"}`。`evidence` 条目写验证层、日期、结果、路径及适用版本。`files` 只列与恢复正确性相关的项目相对文件，脚本记录其 SHA-256；勿加入密钥文件或正在持续追加的大日志。`sources` 放下述原文 anchor。需要省篇幅时引用已有文档；不可省略不可重复操作及未解决问题。完成操作归档后仍用 operation --id 检索；短入口不逐项重复已完成台账。`compaction_limit` 仅在实际 total-scope 阈值已核实时填写正整数；其他情况不填。

新任务增加 records；格式、纠正、来源、失败归档与复核见 [记忆格式](memory.md)。旧JSON仍能读取/保存，新 prepare 要求 batch 和当前迁移复核。batch 范围从已有授权与计划取，不以“找更多问题”代替完成条件；next只推进本批缺口，批次完成再登记下一已授权批次。每个实质批次用稳定且不复用的 batch.id，普通修改、验证和压缩不换 ID；同批内约定节点到达仍由代理复核，不为提醒人为拆批。恢复前核对目标/停止指示，不重复展开已有同版本验证。首次登记使用真实项目目录；Hook不能从父目录发现隔离子目录中的登记。

默认无需登记固定模型/强度：prepare 读取当前 owner 的最新实际 model/effort。确需在下一接续主动调整、且有授权依据时，登记 continuation_settings，例如 {"thinking":"medium","source_record":"本次调整要求ID","for_session":"当前owner的真实ID"}；只改一项时另一项继承实际设置。source_record须为当前已确认、critical且basis=user的有原文记录，不能以助手建议代替授权；变更设置或重新绑定 owner 必须使用新的用户依据。明确恢复默认写 {"source_record":"新的恢复默认要求ID","for_session":"当前owner的真实ID"}，本次返回空设置。

for_session 绑定来源 owner 的接续选择，取消预约后同 owner 可重试；接棒后原绑定失效。旧记录缺少 for_session 时仅保留历史，不覆盖当前实际设置。完整save省略batch/settings仍保留旧内容，不自动重新绑定；recall所示保存值不是最终创建参数。沿用模型须有符合宿主要求的用户授权，本人明确要求“新对话沿用之前模型和强度”可作为依据；无此授权不能用代理建议指定模型。

```text
py -3 -X utf8 SCRIPT save --project PROJECT --task TASK --session SESSION --input INPUT.json --expected new
py -3 -X utf8 SCRIPT recall --project PROJECT --task TASK
py -3 -X utf8 SCRIPT save --project PROJECT --task TASK --session SESSION --input INPUT.json --expected REVISION
py -3 -X utf8 SCRIPT save --project PROJECT --task TASK --session SESSION --input DELTA.json --expected REVISION --patch
py -3 -X utf8 SCRIPT verify --project PROJECT --task TASK
```

`save` 只接受当前 owner，更新必须给 `show` 返回的 revision。失败时保留输入和上一检查点；锁冲突先确认另一操作是否仍在执行，禁止盲删锁。损坏时从 `checkpoints/` 找最后可核验快照，保留损坏现场再人工恢复指针。输入文件可保留在任务目录，避免在全局配置中存业务内容。

## 原文定位与用量

```text
py -3 -X utf8 SCRIPT anchor --path SOURCE --offset BYTE_OFFSET --length BYTE_LENGTH
py -3 -X utf8 SCRIPT source --input ANCHOR.json
py -3 -X utf8 SCRIPT source --input ANCHOR.json --show
py -3 -X utf8 SCRIPT usage --transcript TRANSCRIPT.jsonl
py -3 -X utf8 SCRIPT usage --project PROJECT --task TASK --session SESSION
py -3 -X utf8 SCRIPT cost --transcript TRANSCRIPT.jsonl
```

anchor 默认不复制正文；最多16KiB一段，先按已知对话ID/时间/关键词定位。可变原文用 save --retain-sources 或 source --project PROJECT --input ANCHOR.json --retain 保留小片段，详见记忆格式。source --project 可查保留片段；--show会输出正文，只对已确认非敏感片段使用。会话格式非稳定契约，不能承诺找回未保留且已删除的原文。

`usage` 优先从当前owner的runtime解析最新transcript.path，核实日志身份后读取，避免固定旧日志分段或沿用被子代理污染的样本；也可显式指定一个路径，两种模式不可混用。默认先查末尾256 KiB，未找到时按倍增窗口向前，最大尾部范围8 MiB（最坏累计读取不足16 MiB），跳过大工具/图片行。仅解析token_count的小事件；不把大图片读入模型上下文。超过边界返回scan_limit，过期返回stale_or_future_sample，无兼容事件/文件分别说明原因。unknown不是余量充足。

1.8.3 在 Hook 更新状态前核对日志首条身份（最多64 KiB，超限视为未知）：共享 session_id、文件名及子日志中继承的后续父记录均不能代替当前负责人身份。子代理事件不改父 runtime、日志指针、节流状态或阶段提示；合法负责人日志分段继续使用。未知/不匹配日志不能提供父容量依据；旧污染 runtime 保留原件，等待有效父事件更新，不改写历史或项目检查点。日志格式不是稳定接口，变化时须重新核验。

样本超过5分钟不用于比例判断，last_sample仅为诊断；当前字段是最近请求样本与名义容量，不是精确剩余量或自动压缩阈值。按已核实total-scope阈值可传 --limit N。不修改模型设置绕过压缩。Hook仍45秒节流、同原因unknown去重，不增加模型调用；升级后首次可提示事件提醒当前owner重读Skill。

cost仅在审计/批次结束时按需运行，流式读取指定一个本地transcript的token_count，累计计数去重、排除首样本继承历史，区分缓存/非缓存输入与输出；计数器重置标出可能低估。不自动包括子代理、其他对话或账号额度，不解释价格，不声称净节省。跨对话汇总先按session身份去重，不混入fork继承历史；无可比任务对照则净节省未知。

### 低频阶段提示

1.8.2 复用现有 SessionStart/PostToolUse，随正常事件发现 batch.id 变化或首次观察到未覆盖当前正文的旧决定时，在下一可提示事件给一次“下一安全节点做阶段复核”的内部提示。runtime.stage_review 只保留当前批次、结论摘要及已提示状态；常规保存、用量波动和重复压缩不会重置它。更新短 continuation 结论可确认本阶段已处理，不要求刷新完整 memory_review；同次保存新批次和新结论不再提示。已完成目标、交接预约中及旧 owner 不提示。

沿用45秒 PostToolUse 节流，Stop/PreCompact 等只记状态或回执，不强制产生新一轮；无新增 Hook、轮询、摘要调用或聊天扫描。runtime.continuation_review.due_at_safe_boundary 仍反映完整复核/压缩状态，不能当作反复提示或必须迁移的命令。自然语言 next_check 是否已到达、临时限制是否仍适用须由代理核对；提示不证明复核已经完成。安装不改项目检查点，已有 owner 会在后续可提示事件获知新指导。

## 交接受阻与多对话

同一批次也看目标、交付范围、验收条件、恢复路径和新的压缩事件。普通存档、入口内容更新和重读不会单独重发接棒提示。一次压缩前后共用一次提醒。持续受阻时优先看阻碍，不重复要求建聊。

- 建聊被拒时先核查询结果。确认未建立才按下节取消，保留旧负责人。把当前进度、具体拒绝原因和解除条件一次告诉用户。结果未知时只查原预约。不得绕过审批。
- review_blocker 表示先查回执和 blocker_next_check。原条件不变就沿用已有说明，只更新实质进度。出现新依据时核对用户原话、权限范围、当前角色和在途操作。在已有 continuation.reason 引用变化依据。核实可迁移后直接使用原 prepare --review，无需先写一次解除状态。格式 9 的新版取消记录保存原理由摘要，仅改时间而沿用原理由会被拒绝。文字变化不授予权限。旧取消回执保留原校验。
- 命令行 recall 默认读 CODEX_THREAD_ID，也可用 --session 传实际对话 ID。reader 只读主账，需求入口在项目现有记录留用户决定与出处，专项只写获准范围的交件和未完事项。两者均不自行接管或重派，只有获准时才跨对话通知。successor 按原预约核验，接受前只读。缺少身份时核对 owner，不能凭提示取得权限。

## 一次接棒

仅在用户明确授权创建和执行、且宿主允许时创建任务；无此授权交付 prompt 文件即可。Skill 自身不提供创建任务或外部操作的授权；项目与工具的更高优先级边界继续适用。

1. 在安全节点核实原文、当前范围、独立下一步、工具、创建和执行授权，查明在途或未知结果。格式9可将原本交给 save --patch 的完整 `{"memory_review":{...}}` 文件直接传入 `transfer --action prepare --review FILE`。只接受这一字段。保留真实的五项核对、critical_ids、basis_sha256、continuation.context_sha256 和当前 migrate 决定。校验和预约共用当前写入锁，失败不会单独发布复核。若已保存有效决定，仍用原 prepare。不要同时跑两条路径。成功后按返回的 request_id 及冻结设置执行下步。
2. 用已有 create_thread：先 list_projects，遵守worktree/local规则、目录及设置继承授权。传递prepare返回的continuation_settings，不能直接传note历史字段。默认从当前owner的runtime.transcript.path读取最近同一条turn_context.model/effort，校验session_meta身份，交接时按 8 MiB 分块回查，找到即停，最多 64 MiB。用量采样上限不变；未登记路径时 prepare 可加 --transcript REAL_LOG。缺文件、身份不符、字段/格式未知或超界未找到均在预约前失败，不回退旧值。仅 for_session 对应当前owner的调整生效：部分调整继承另一项，完整指定或明确恢复默认可用用户依据；不支持的设置不能自动替换。handoff冻结值不在后续阶段重算；旧预约按原值完成。提示词携带短入口、request_id、批次及来源，要求先只读核对；未释放则READY并等旧任务消息，不fork整段聊天。
3. 调用返回真实 threadId 后 `transfer --action target --successor ID`。只有 clientThreadId 时等待解析；回执不明先查创建结果，禁止再次 create。失败记录保留，不自动清除预约。
4. 确认旧任务代码/外部操作已停且现场仍匹配，`transfer --action release`；之后旧任务仅查询回执和发送交接消息，不再写本任务文件。用 `send_message_to_thread` 将 `request_id`、真实 successor ID、RELEASED revision 和无在途写入的说明发给刚创建的任务，明确“核验后 accept，立即继续，不等待用户回复”。消息失败先查投递/运行结果，不自动重复释放或创建。
5. 新任务核对原目标、权限、文件和原文，确认旧 writer 已释放及无冲突，再 `transfer --action accept --session SUCCESSOR`。新policy4在bind前读取接棒方最近实际model/effort，与冻结值一致才接受；Hook尚未登记接棒日志时加 `--transcript SUCCESSOR_REAL_LOG`，校验该日志身份为SUCCESSOR。设置不符、未知或日志缺失则保留RELEASED与原owner，接棒方继续只读；纠正宿主设置并取得真实新日志证据后重试同一预约，禁止另建任务绕过。matched回执保留实际来源；明确恢复默认的空设置记explicit_defaults_requested，不冒充实际值已匹配。旧policy1/2/3预约按原策略完成；--transcript只允许prepare/accept，不能改冻结值。核对owner、request_id、ACCEPTED后执行next。工具不代替真实在途操作与项目writer核验，脚本不会修改宿主设置；不要让双方互等结束。
6. 旧任务使用 `wait_threads` 的 cursor 等待接棒进度，单次最多 60 秒；核对 ACCEPTED/owner 和实际进展后结束旧任务，并提供新任务入口。达到等待上限或工具失联时保留待确认状态，不推定失败、更不重新写入或新建。用户已要求切换界面时可用 `navigate_to_codex_page` 打开新任务；界面切换与后台执行是两件事。

每条 transfer 命令同样带 `--project PROJECT --task TASK --session SESSION --expected REVISION`，每次变更后使用返回的新 revision。同项目可共享记录；使用新 worktree/另一机器时先安全搬运脱敏交接资料、核对源码并重新登记真实路径，不复用旧目录身份。不能安全搬运时交付提示词并说明未完成接棒。

工具不可用/接续失败时，保留当前owner、预约及已有handoff-prompt；不要循环新建任务、启动调度器或假报成功。尚未预约且创建/投递工具缺失，记录unavailable与具体缺失能力、下次能力变化时复核，并简短告知用户。在原任务压缩恢复后继续独立事项；不重复搜索未变化的工具，必要时交付短正文。任务完整结束时保存 `"completed": true`，用户停止优先，不用Stop钩子强制续跑。

格式9复用现有 Hook。发生压缩事件或连续两个不同的 PostToolUse 样本估算余量不高于 20% 时，当前负责人保留接棒提示。单个高样本、同样本重复、未知用量都不触发。旧版 compacted_since_decision 可沿用。当前首屏 recall --brief 和范围或决定变更的保存结果会给出 handoff_action。prepare_at_boundary 在本段成果可交付、下一项明确获准且能安全切换时执行。wait_scope 先核更新的原话或等待范围确认。resume_reservation 只处理原预约。review_blocker 先核阻碍和解除条件。新负责人不继承旧人的压力信号。

提示不等于权限或已预约。没有 Hook 也按实际任务边界处理。等待决定、临时限制或工具受限时保留原因和具体解除条件。条件满足就在下一项工作前落实，不把能在原对话继续当成顺延理由。无需逐次刷新决定。新格式9预约记录所用决定摘要，取消或接受后再预约须有新的真实决定。仅完成记忆维护、没有独立下一步时不换对话。

只有查询确认创建失败，或已创建的 successor 明确停止且未接手后，旧 owner 才可保存脱敏查询回执并执行 `transfer --action cancel --cancel-receipt PROJECT_RELATIVE_RECEIPT`。脚本保存回执哈希与原预约；取消后可恢复旧任务。回执不明不可取消预约，不通过取消规避重复创建检查。

## 安装与维护

个人级安装保留原全局约定，仅替换开发连续性专用区块；Hooks 合并而不覆盖其他处理器。安装脚本提供备份、文件哈希清单和恢复命令。更换机器重跑安装以绑定本机 Python/Skill 路径。

Hooks 必须经 Codex 的信任机制核准后才运行。已存在的信任不代表修改后的配置仍可信。安装不直接改写信任数据库，不用 bypass 标志。Hook 无法读取或保存时显示失败，保留旧检查点；格式变化须重新核验。

### 大输入与异常提示

v1.11.1 沿用原 Hook。输入达到 128 KiB 时分块处理，校验转义，超出 65,536 个原始字符的字符串值用占位数组替代。事件处理只接收顶层 hook_event_name、session_id、cwd、transcript_path、source。嵌套工具输出不能提供身份。路由字段被替代或格式异常时拒绝处理。图片和工具正文不写入状态或回执。

单次输入上限 32 MiB，精简后的 JSON 上限为 2,097,152 个字符。超过限制、结构或身份字段异常时明确提示，不能据此认定回执已保存。先核对相应事件和最新决定，不重放外部操作。旧记录保持可查。

仅已验证的负责人在 PostToolUse 采样阶段遇到相同错误时，五分钟内合并重复提示。任务目录的 sample-warning-会话ID.json 只保存上一次错误类别和时间。压缩、启动、停止、中断与结束的失败不合并。提示不包含原始输入或异常正文。

能力验收分为文件已安装、运行时可发现、已信任、真实事件已运行、自动换任务已实测；不可合并称为全部自动化通过。仅触发钩子或语法测试不证明完整接棒。

## 安全导出给 v1.8.3

通常直接用 v1.9 或兼容版本继续最新修订。只有确需旧程序续写时，由当前负责人在安全节点备份最新快照、可达归档、相关来源与回执，先用新版预演：

```text
py -3 -X utf8 SCRIPT export-v7 --project PROJECT --task TASK --session OWNER --expected LATEST_REV --dry-run
```

预演通过且修订未变，再执行同一命令去掉 `--dry-run`。它生成新的格式7修订并记录 `compat_from_revision`；正文、负责人、原交接回执和历史链接不变。执行后核对返回的修订、最新决定、旧引用和下一步，才交回 v1.8.3。预演本身不发布。最新指针才证明操作已提交；中断先查询，不用旧快照或单独的提示文件覆盖进度。

正文仍超旧 48 KiB、交接尚在进行、已经不是原负责人/修订、存在旧版读不懂的归档，或来源/失败回执失配时，保留最新状态并继续用兼容版本。不要删除历史或批量改写归档以通过导出。导出可写不代表旧版一定有余量新建预约。旧版先报“project/task/version”时，恢复兼容程序，不还原项目指针。
