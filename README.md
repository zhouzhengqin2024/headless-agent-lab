# Headless SWE Agent Lab

使用 Python 标准库编排 Codex CLI 的小型代码修复实验。项目把目标、调用预算、测试验收和留痕放在编排层，源码分析与编辑由 Codex 提供。适合复现“代理提出修改，固定测试决定是否接受”的工程流程。

## 核心功能

- 单任务和 JSON 批次执行，支持按前置任务结果跳过依赖。
- JSONL 事件、退出码、标准错误、最终输出和每轮独立验证记录。
- 确定性的文件计数验证，失败反馈、最多两次额外重试、批次预算和默认 1000 秒调用超时（支持每次调用覆盖）。
- 从固定缺陷初始化独立工作目录，执行原缺陷测试、回归测试，记录补丁和测试结果。

```mermaid
flowchart LR
    S["单任务命令"] --> A["run_agent.py：执行与记录"]
    T["tasks.json"] --> B["run_tasks.py：依赖、预算与计数快照"]
    R["修复实验命令"] --> F["repair_experiment.py：初始化与基线测试"]
    B -->|配置验证| W["workflow.py：尝试与反馈"]
    B -->|未配置验证| A
    F -->|复现缺陷| W
    W -->|调用执行函数| A
    A --> C["Codex CLI：读取或编辑"]
    A --> L["JSONL、最终回答与 CLI 状态"]
    A -.->|返回执行状态| W
    W -->|调用验证函数| D["独立验证：文件快照或固定测试"]
    D -->|结论与反馈| W
    W --> E["最终状态、验证与实验证据"]
```

## 目录

```text
run_agent.py               单任务 CLI 和通用 subprocess 调用
run_tasks.py / tasks.json  批次入口与示例配置
workflow.py                每轮记录、验证反馈与预算
verifier.py                文件快照与独立计数规则
repair_experiment.py       初始化和验收运费修复实验
experiment/fixture/        原始缺陷程序和固定测试
test_*.py                  离线测试
evidence/                  脱敏的技术验收数据
MVP_RELEASE_REPORT.md      实际验收与发布检查
```

## 环境与快速开始

需要 Python 3.10+。跑离线测试无需安装依赖或登录。真实调用需要运行可用的 Codex CLI、有效认证和网络。macOS 上可通过 Homebrew 安装官方 CLI。本项目检查的版本为 `0.171.0`，详见 [Codex CLI 文档](https://developers.openai.com/codex/cli)。

```sh
brew install --cask codex   # 已安装时跳过
codex --version
codex login status          # 如未登录，在终端运行 codex login
python3 -B -m unittest -v
```

在项目根目录运行：

```sh
python3 -B run_agent.py '只读检查当前目录，简要说明项目结构。'
python3 -B run_tasks.py --max-calls 5
```

单任务默认使用只读沙箱，输出在 `results/`，重复运行会更新该目录的单任务输出。批次输出保存在 `results/tasks/run-*/`。配置项为 `id`、`prompt`，可添加 `verify`（`python` 或 `tests`）和 `depends_on`（引用排在前面的任务 ID 的数组）。未配置 `verify` 的旧任务只有执行状态。退出码为 0 代表进程正常结束；配置了验证的任务还需要独立规则通过。

## 复现真实修复实验

在普通 Mac 终端进入项目根目录，先检查是否能启动沙箱。以下预检不调用模型：

```sh
command -v codex
codex --version
codex login status
codex sandbox /usr/bin/true
```

预检通过后运行第一次实验：

```sh
python3 -B repair_experiment.py --max-calls 3
```

终端会打印本次输出目录。检查该目录下的 `report.json`。若发现 `environment_blocked` 或 `stderr.txt` 明确显示本地权限、登录或环境受阻，停止验收并保留记录。若没有环境阻塞，使用同一条命令运行第二次，包含第一次的普通业务失败情形。两次合计最多六次 Headless 调用，每次从未修复模板建立全新的工作目录。

结果保存在 `experiment/runs/run-*/`。每次验收须确认：

1. `baseline.json` 的缺陷测试退出 1，回归测试退出 0。缺陷为小计恰好 5000 分仍被收取 599 分。
2. `report.json` 的 `state` 为 `passed`，`execution_success` 和 `verification_success` 均为 `true`。
3. 通过轮次的 `repair/attempt-N/` 包含真实 CLI 的 `events.jsonl`、独立测试日志 `defect.txt` 和 `regression.txt`，二者退出码在 `verification.json` 中均为 0，并有对应的 `change.diff`。

只复现基线可运行 `python3 -B repair_experiment.py --max-calls 0`。这会写基线证据并返回非零，因为没有执行修复。

## 真实应用：修复 FitGap 的技能误判缺陷

`applications/fitgap/` 把同一套编排（`run_agent`、`run_verified`、`Budget`）用于真实项目 [FitGap](https://github.com/zhouzhengqin2024/FitGap)。缺陷未经人为构造：职位描述里的全大写标题和地名缩写（ABOUT US、REQUIREMENTS、UK 等）被识别成"技能"并计为缺失。例如简历和职位都只要求 Python、SQL，匹配分却只有 33%。

- 固定验收测试 `acceptance_test.py`：标题词和地名不再算作技能，匹配分为 100；GDPR、SAP 这类真实缩写仍被识别。该文件不进入代理工作目录，每次验证注入到全新副本里运行。
- 回归测试：FitGap 现有的 `analysis.tests`（355 项）。
- 代理只能修改技能提取相关的 4 个文件，修改 `analysis/tests.py` 会直接判失败且不重试。
- 每次运行输出到 `applications/fitgap/runs/run-*/`：`task.json`、`baseline.json`、每轮的 `events.jsonl`、`change.diff`、测试日志、`report.json`、`report.md`，通过时附 `fix.patch`。

在普通 Mac 终端运行（FitGap 与本仓库放在同一父目录下）：

```sh
python3 -m venv ~/.venvs/fitgap && ~/.venvs/fitgap/bin/pip install -r ../FitGap/requirements.txt
# 只跑基线，不调用模型：预期验收失败，现有回归测试通过
~/.venvs/fitgap/bin/python -B applications/fitgap/repair_fitgap.py --fitgap ../FitGap --max-calls 0
# 真实修复：最多 3 轮 Codex 调用
~/.venvs/fitgap/bin/python -B applications/fitgap/repair_fitgap.py --fitgap ../FitGap --max-calls 3
```

真实运行结果：第 1 次 1 次调用通过但补丁过拟合，加入隐藏测试后第 2 次 1 次调用通过 5 项验收和 355 项回归，补丁可推广到未见过的标题。详见 [FitGap 修复运行记录](evidence/fitgap_repair_runs.md)。

适配器离线测试（Codex 用 Mock，FitGap 测试真实运行）：`cd applications/fitgap && ~/.venvs/fitgap/bin/python -B -m unittest -v test_repair_fitgap`。

### 新增验收样本后的真实修复结果

根据用户提供的本地 Mac 终端报告（运行 ID `run-0c9vpt13`，FitGap 源提交 `515c6d28`），新增 held-out 样本后从原始缺陷重新执行修复：

| 指标 | 修复前 | 修复后 |
| --- | --- | --- |
| 固定验收测试（含新增样本） | 5 项中 3 项失败 | 5/5 通过 |
| 原项目回归测试 | 355/355 通过 | 355/355 通过 |

总耗时 **162.052 秒**，真实 Codex 调用 **1 次（上限 3 次）**，首轮通过。补丁在 `analysis/skill_candidates.py` 增加章节标题模式及地名缩写过滤。补丁尚未应用到原始 FitGap 或部署上线。

本次通过额外样本检验修复，但固定测试的失败输出可能向模型暴露样本，不能视为严格盲测，也不能证明所有 JD 均能正确处理。真实失败后的重试尚未验证；标题正则可能误滤真实技能，候选代码验证仍缺乏完整的宿主隔离。此次文档更新依据用户提供的终端报告，未独立重跑原始实验。见 [脱敏实验摘要](evidence/fitgap_heldout_summary.json)。

## FitGap 验收完整性修复与回归

已审查并应用隔离任务生成的补丁，并补强两项审查发现：候选伪造 `Ran N tests / OK` 输出，以及不完整基线把回归数量降低。可信探针在导入候选前安装 unittest 执行观察，父进程从不可修改测试源码独立提取测试身份清单，逐项核对开始、结束、成功和跳过/失败记录；五项验收及全部预期回归都必须完整通过。文本摘要仅用于辅助检查与留痕。

保留了[独立回归和隔离修复任务](tasks/fitgap-verification/README.md)。当前默认基线已通过，零预算检查返回 `already_verified`，不会调用 Codex 或生成新补丁；旧版适配器可通过 `--baseline-target` 只读载入，在副本中复现、修复、验证并重试。任务外层同样核对结构化执行记录，防止导入候选时打印假摘要后提前退出。

```sh
python3 -B -m unittest -v
python3 -B regressions/test_fitgap_execution.py -v
python3 -B tasks/fitgap-verification/test_task.py -v
python3 -B tasks/fitgap-verification/run_task.py --max-calls 0
# 使用已安装真实 FitGap 依赖的 Python；包含完整 355 项回归及 5 项验收
/path/to/fitgap/python -B -m unittest discover -s applications/fitgap -p test_repair_fitgap.py -v
```

此前七项测试失败源于工作区默认超时已调为 1000 秒、测试仍固定要求 120 秒。本次保留 1000 秒，增加每次调用的 `timeout_seconds`；FitGap 传入自身的 600 秒配置，不再改写执行器全局常量。测试继续校验实际超时参数、退出码 124 和超时前日志，并新增独立覆盖参数及默认值不受污染的检查。

验收记录：根目录 18 项、独立回归 4 项、隔离任务 6 项、真实 FitGap 适配器 4 项全部通过；真实项目在副本中完整执行 355 项回归及 5 项验收。没有新增真实模型调用，已知正确的业务编辑仅作为测试替代，不修改原始 FitGap。原补丁单独通过旧测试，但增强测试揭示两项缺口，不能把它原有的 `passed` 记录当作充分验收。详见[审查与脱敏证据](evidence/fitgap_verification_review.md)。

观察器与候选仍在同一 Python 进程中，能够抵御已测试的输出伪造和提前退出，但不能证明可安全执行任意恶意 Python。可信测试源码和探针必须由编排器控制；动态测试生成暂不支持并直接拒绝。原始 FitGap、固定验收文件和主分支不随本次 PR 修改。

## 验收结果与限制

**MVP 技术验收通过。** 在普通 Mac 终端完成两个独立的真实 Codex 修复实验。每次从原始缺陷开始、调用一次，均将 `subtotal_cents > 5000` 改为 `subtotal_cents >= 5000`。原缺陷测试从失败变为通过，两项回归测试在修复前后均通过。发布收尾离线核对了两组事件、代码快照、固定测试哈希和补丁，并实际重跑了保存的前后快照。

早期受管执行环境曾在 CLI 初始化阶段拒绝本地 socket 和子沙箱。验收改在普通 Mac 终端完成，权限限制没有被修改。17 项离线测试覆盖编排、依赖、超时、有限重试和验证边界。两次真实实验都在首轮通过。失败后的反馈和重试流程由 Mock 验证，真实模型在重试中的表现尚未验证。两个样本仅验证该运费边界缺陷可重复修复。

可复核资料见 [脱敏验收摘要](evidence/acceptance_summary.json) 和 [MVP 验收报告](MVP_RELEASE_REPORT.md)。早期真实只读批次报告的文件数是当时结果，缺少原文件快照，不能代表当前数量。

## 安全边界与 AI 辅助开发

计数任务只读。修复入口将工作目录限定到新建的实验副本，使用 `workspace-write`、禁用审批提权并排除默认临时写入目录。固定测试不在代理工作目录，编排器核对测试完整性并在独立 Python 进程中对保存的候选快照执行。候选代码限制为本练习所需的简单语法。真实日志可能含本地路径或提示词，默认排除在发布之外。工作区沙箱不是完整的读隔离，也不应作为运行任意不受信代码的通用边界。

本项目使用 AI 协助实现、测试和文档编写。Python 层处理执行、验证、依赖和记录，Codex 负责代理推理、工具调用和代码编辑。实验验证覆盖一个人为构造的运费缺陷和一个 FitGap 真实技能误判缺陷，不能据此推断通用自动修复能力。
