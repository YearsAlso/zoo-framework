## ADDED Requirements

### Requirement: 收回后的 Worker MUST NOT 再被派发

框架管理器收回一个 Worker 后，后续调度轮次 MUST NOT 再执行该 Worker。只从注册记录中删除、但仍留在调度中的 Worker，MUST NOT 被视为已经收回。收回请求生效后，即使该 Worker 当前这一次执行尚未结束，也 MUST NOT 再开始新的执行。

#### Scenario: 收回后不再执行
- **WHEN** 一个已启用的 Worker 至少被执行过一次，随后被收回，再触发后续调度轮次
- **THEN** 该 Worker 不再被执行

#### Scenario: 正在执行时收回后不再开始新的执行
- **WHEN** 一个循环执行的 Worker 正在执行时被收回，当前这一次随后结束，再触发后续调度轮次
- **THEN** 该 Worker 不再开始新的执行

#### Scenario: 启动后注册的 Worker 仍会被调度
- **WHEN** 框架管理器启动后注册一个 Worker，随后触发调度轮次
- **THEN** 该 Worker 被执行
