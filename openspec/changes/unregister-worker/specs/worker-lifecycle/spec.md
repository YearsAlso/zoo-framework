## ADDED Requirements

### Requirement: 已被占用的注册名 MUST NOT 被再次注册

框架管理器 SHALL 以注册名标识一个已启用的 Worker。该注册名已被占用时，再次注册 MUST 失败并抛出异常，错误信息 MUST 包含该注册名。失败 MUST NOT 替换已经启用的 Worker，MUST NOT 再增加一个同名 Worker。收回尚未完成、该 Worker 仍在结束当前这一次执行时，该注册名 SHALL 仍视为已被占用。

#### Scenario: 重复注册同名 Worker 被拒绝
- **WHEN** 框架管理器已按某个注册名启用一个 Worker，调用方再次用同一注册名注册
- **THEN** 注册失败并抛出异常，错误信息包含该注册名，原先启用的 Worker 仍是唯一实例

#### Scenario: 收回尚未完成时同名注册被拒绝
- **WHEN** 某 Worker 已被要求收回，但仍在结束当前这一次执行，调用方用同一注册名再次注册
- **THEN** 注册失败并抛出异常，错误信息包含该注册名

#### Scenario: 收回完成后同一注册名可以再次启用
- **WHEN** 某注册名对应的 Worker 已收回且销毁完成，调用方再次用该注册名注册
- **THEN** 注册成功，该 Worker 在后续调度中被执行

### Requirement: 框架管理器 MUST 能按注册名收回 Worker

框架管理器 SHALL 提供按注册名收回 Worker 的入口。收回使用的名字 MUST 是注册时给出的名字，MUST NOT 要求调用方改用 Worker 的实例名。收回一个并未启用的注册名 MUST 失败并抛出异常，错误信息 MUST 包含该注册名。收回成功后，该注册名 MUST NOT 再处于已启用状态。空闲的 Worker 被收回时，其销毁 MUST 在收回完成前执行。正在执行的 Worker 被收回时，系统 MUST 允许当前这一次执行结束，MUST 在这一次结束之后再执行销毁，MUST NOT 在这一次仍在执行时销毁该 Worker，MUST NOT 声称已经强制结束该执行。未被收回的 Worker 在框架管理器停机时，销毁仍 MUST 按既有停机行为执行。

#### Scenario: 按注册名收回空闲 Worker
- **WHEN** 调用方用注册名收回一个当前没有在执行的已启用 Worker
- **THEN** 该 Worker 的销毁被执行，该注册名不再处于已启用状态

#### Scenario: 收回并未启用的名字被拒绝
- **WHEN** 调用方收回一个并未启用的注册名
- **THEN** 收回失败并抛出异常，错误信息包含该注册名

#### Scenario: 正在执行时收回等到这一次结束再销毁
- **WHEN** 调用方收回一个正在执行的 Worker
- **THEN** 当前这一次执行继续到结束，销毁发生在这一次结束之后，而不是收回请求刚发出时

#### Scenario: 未收回的 Worker 在停机时仍被销毁
- **WHEN** 已启用的 Worker 未被收回，框架管理器停机
- **THEN** 该 Worker 的销毁被执行

#### Scenario: 收回后再停机不会重复销毁
- **WHEN** 某 Worker 已被收回且销毁已执行，随后框架管理器停机
- **THEN** 该 Worker 的销毁不会再执行一次
