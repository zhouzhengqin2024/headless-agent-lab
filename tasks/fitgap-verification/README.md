# FitGap 验收完整性：独立回归与隔离修复任务

对应工程审查的第一个 P1 问题。独立回归和隔离任务已经保留，并在审查生成的补丁后补强了输出伪造与基线不足检查。可信 `acceptance_test.py` 未修改，仍要求五项完整通过；原始 FitGap 只读。

## 运行回归

在仓库根目录运行，需 Python 3.10+ 和本地 Git，无需 Django、真实 FitGap、网络或 Codex：

```sh
python3 -B regressions/test_fitgap_execution.py -v
```

当前四项测试必须全部通过，负向测试保留全部六个原始子用例：导入时 `SystemExit(0)`、零测试、全部跳过、部分验收、回归全部跳过、部分回归。此外覆盖伪造 `Ran N tests / OK` 后退出，以及基线只执行一项回归但可信源码明确包含三项时必须在调用代理前失败。完整五项验收及全部三项夹具回归必须仍能通过并产生补丁。不使用 `expectedFailure` 隐藏缺陷。

测试创建临时 Git 仓库和最小 Django 兼容夹具，运行真实适配器、工作流、测试命令及子进程，仅用可控编辑代替 Codex。原有五项验收源码原样注入，shim 仅提供 `SimpleTestCase`。测试结束清理临时仓库，无 Git 远程操作。夹具用于检查编排器契约，真实 FitGap 的 355 项回归另由适配器集成测试完整执行。

## 准备或执行隔离任务

```sh
# 当前代码已修复：返回 0 / already_verified，零次调用，无新补丁
python3 -B tasks/fitgap-verification/run_task.py --max-calls 0

# 在副本中复现指定旧版适配器，不调用模型；缺陷复现时返回 1 / budget_exhausted
python3 -B tasks/fitgap-verification/run_task.py --max-calls 0 \
  --baseline-target /absolute/path/to/old/repair_fitgap.py

# 后续修复旧版本，需要可用且已认证的 Codex CLI，最多三轮
python3 -B tasks/fitgap-verification/run_task.py --max-calls 3 \
  --baseline-target /absolute/path/to/old/repair_fitgap.py
```

`--baseline-target` 只读载入目标文件，依赖、执行探针和外部回归仍使用本项目的可信版本。没有该参数时检查当前版本；如果基线已通过，不消耗预算。若基线外层测试未完整结束、正向对照失败或工作流测试失败，则直接拒绝启动修复。基线确实完整复现缺陷时，才进入现有 `run_agent.run_agent(repair=True)`、`workflow.run_verified()` 和 `Budget`，沿用失败反馈、最多三轮重试和环境阻塞停止机制。没有改写只读计数任务的 `tasks.json` 格式。

仅允许修改隔离副本中的 `applications/fitgap/repair_fitgap.py`。其他文件改动、增删文件、符号链接和硬链接均被拒绝；验证时冻结候选字节，只有执行成功且独立验证通过才从同一份字节生成 `fix.patch`。任务不会自动应用、提交或推送补丁，不修改原始 FitGap，不连接 GitHub。

终端打印 `results/fitgap-verification/run-*/`，包含：

- `task.json`、`prompt.txt`：范围、预算、输入及可信检查器 SHA-256、完整提示。
- `pristine/`、`workspace/`：输入和编辑副本，不含 `.git`。
- `trusted/`：代理工作区之外的固定回归。
- `baseline.json`、`baseline/*.txt`、`*-execution.json`：原始日志、外层测试清单和框架执行证据。
- `repair/attempt-N/`：每轮 CLI 输出、失败反馈、独立验证、候选快照和通过时的差异。
- `report.json`：结果、实际调用数、补丁；已通过的基线不会生成 `repair/` 或补丁。

## 完成证据和可信基线

`execution_probe.py` 在导入候选前观察 unittest 的开始、结束、成功、失败、跳过和 runner 返回；命令退出后另写结构化报告。`execution_evidence.py` 在父进程解析可信测试源码，独立计算测试身份清单，要求每项开始并结束一次，全部成功，不能跳过、预期失败或发生错误。Django teardown 日志不影响此证据。人类可读的 `Ran / OK` 摘要只作附加检查，不能代替执行记录。

验收固定五项；回归清单来自受保护的完整 `analysis/tests.py`，不以本次实际执行数量定义预期。固定测试及回归源码哈希和预期数量写入任务记录，候选清单必须与基线一致。真实项目当前为 355 项，夹具为三项；不通过降低标准适配不同数量。动态 `load_tests`、未知继承或空清单拒绝运行，必须先审查并扩展清单实现，不能静默接受较少测试。

任务外层也使用执行探针，防止被修复适配器在导入时打印假摘要后退出。外部回归四项及既有验证/工作流六项都必须完整通过。

## 验证全部新旧测试

```sh
python3 -B -m unittest -v
python3 -B regressions/test_fitgap_execution.py -v
python3 -B tasks/fitgap-verification/test_task.py -v
# 使用已有 FitGap 依赖环境，FITGAP_DIR 默认 ../FitGap
/path/to/fitgap/python -B -m unittest discover -s applications/fitgap -p test_repair_fitgap.py -v
```

验收结果为 18 + 4 + 6 + 4 = 32 项全部通过。适配器集成测试另外在副本中完整执行真实 FitGap 的 355 项回归及五项验收，已知正确的编辑仅用于替代代理行为。隔离任务六项检查覆盖零预算、已修复基线不调用、失败反馈/重试、保护文件、无效编辑拒绝、真实验证通过后的补丁生成及外层输出伪造。

保留执行器默认 1000 秒，修正旧测试仍断言 120 秒的配置冲突；新增 `timeout_seconds` 每次调用覆盖，FitGap 传入 600 秒而不改写全局变量。退出 124、日志保留及默认值不受覆盖调用影响均继续验证。

## 风险和证据边界

探针与候选在同一 Python 进程中，已验证的输出伪造、提前退出和数量不足不能通过，但恶意 Python 可反射或改写进程内观察器；结构化报告不是任意代码的可信安全隔离。编排器控制测试源码、探针和执行环境是前提。要处理任意敌意候选，需要另加宿主级隔离，不能靠随机标记或文本正则宣称安全。当前也没有对原始输入本身被人为削减测试的情况作安全承诺，调用者必须提供完整可信测试源。

本次没有新模型调用。补丁生成、失败重试使用代理替代编辑进行真实测试验证；不会宣称重跑了原来的真实模型实验。详见 [审查及脱敏证据](../../evidence/fitgap_verification_review.md)。
