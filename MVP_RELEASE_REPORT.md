# MVP 技术验收报告

**最终状态：PASSED。** 两次真实 Codex 修复分别从原始缺陷开始，均以一次调用通过独立验收。自动化测试与发布内容审计通过。

## 功能与验证层次

| 功能 | 验证结果 |
|---|---|
| Python subprocess、真实 CLI、单任务和 JSON 批量执行、JSONL、状态落盘 | 历史真实只读运行成功。本轮自动化覆盖入口、参数、日志和退出码。历史计数不代表当前文件数量。 |
| 独立计数验证与过期检查 | 本地规则和实际文件快照已验证，测试覆盖正确、错误、无法解析、缺失和过期。 |
| 验证反馈、有限重试、依赖跳过、总调用预算 | 自动化以 Mock 替代 CLI，实际执行编排和本地验证。已覆盖明确的启动拒绝，遇到该错误停止本轮预算内所有后续调用。 |
| 超时与异常退出 | 自动化覆盖 120 秒调用超时、非零退出和答复缺失。实验测试子进程另有 10 秒超时。 |
| 历史结果隔离与实验初始化 | 两次真实实验使用不同目录，均从同一原始缺陷开始。自动化另覆盖零调用初始化和历史保留。 |
| 修复沙箱与真实写入 | 自动化核对沙箱参数与工作目录。真实事件及落盘证据显示两次都更新了实验副本内的 `shipping.py`，随后通过外部测试。此验收未测试任意越界读写。 |

## 变更与测试

最终收尾仅更新 `README.md`、本报告和 `evidence/acceptance_summary.json`，没有修改源码或测试。此前 MVP 实现变更如下。

- 修改 `run_agent.py`，显式关闭子进程的交互式标准输入，限定修复时的沙箱权限。
- 修改 `workflow.py`、`run_tasks.py`，从历史 stderr 中已确认的启动错误提取明确的环境阻塞状态，避免重试消耗。
- 修改 `repair_experiment.py`，用同一份受信测试字节执行基线与验收，对保存的候选快照执行两套测试。测试文件被修改、删除或替换时关闭验收并停止重试。
- 补充 `test_run_agent.py`、`test_run_tasks.py`、`test_workflow.py`、`test_repair_experiment.py` 的覆盖与兼容检查。
- 新增 `README.md`、`.gitignore`、`.editorconfig`、`evidence/acceptance_summary.json` 和本报告。

命令 `python3 -B -m unittest -v` 共 **17 项，17 通过，0 失败**。发布文件临时副本使用同一命令也通过 17 项。实验基线的固定缺陷测试预期失败，不计入这 17 项。

## 真实 CLI 与重复实验

此前受管执行环境中的 CLI 0.171.0 能报告登录状态。历史计数两次、修复一次在 in-process app-server 初始化时因 `Operation not permitted` 退出。无模型探针也证实该环境拒绝 Unix socket 绑定与嵌套 macOS Seatbelt 沙箱。随后用户在普通 Mac 终端完成两次实验。最终收尾没有发起新的真实调用，也没有改变沙箱权限。

| 验收样本 | 基线缺陷 | 基线回归 | 修复后缺陷 | 修复后回归 | CLI 调用 | 执行加验证耗时 |
|---|---|---|---|---|---:|---:|
| Mac 终端实验 1 | 0/1，599 ≠ 0 | 2/2 | 1/1 | 2/2 | 1 | 12.635 秒 |
| Mac 终端实验 2 | 0/1，599 ≠ 0 | 2/2 | 1/1 | 2/2 | 1 | 15.232 秒 |

两份日志各含独立的会话开始及模型轮次完成事件。第 1 次记录了成功的 shell 写入，第 2 次记录了成功的文件更新。两次的轮次用量与 `attempt.json` 一致，最终消息与 `result.txt` 一致，CLI 均退出 0。这些工件共同支持真实 CLI 执行的结论。原始事件、会话标识和路径不进入发布副本。

离线审核确认两份基线都与原始模板逐字节相同，两个候选快照均与各自工作目录的最终文件相同。按快照重建的差异与保存的补丁一致，唯一变化为 `>` 改为 `>=`。两份验证记录中的固定测试 SHA-256 均匹配当前受信测试。使用同一份测试重新运行两组前后快照，得到与原始记录相同的退出码和测试结论。

历史离线基线同样复现缺陷。历史 Mock 计数覆盖答案错误后重试，Mock 修复覆盖失败反馈后通过。真实两次修复均在首轮成功，真实模型失败后的重试表现 **NOT VERIFIED**。本验收只覆盖同一个人为构造的运费缺陷，不能推断通用修复能力或总体成功率。[脱敏验收摘要](evidence/acceptance_summary.json) 保存了快照和测试哈希、补丁、测试退出码与模型用量。

## 安全与发布

在隔离的临时发布副本按以下清单检查文件并复跑测试。源码和脱敏摘要不包含本地绝对路径、账号标识或常见凭据格式。检查覆盖清单内容，不等同于对未来文件或 Git 历史的扫描。原始日志、运行目录、缓存、认证文件和私人笔记保留本地，由忽略规则与发布清单排除。

发布清单：

```text
.editorconfig
.gitignore
README.md
MVP_RELEASE_REPORT.md
run_agent.py
run_tasks.py
tasks.json
workflow.py
verifier.py
repair_experiment.py
test_run_agent.py
test_run_tasks.py
test_verifier.py
test_workflow.py
test_repair_experiment.py
experiment/fixture/check_shipping.py
experiment/fixture/shipping.py
evidence/acceptance_summary.json
```

修复代理只能在受限实验工作目录申请写入，测试在该目录之外。工作目录与沙箱并非完整的读隔离。候选语法检查仅支持本实验需要的简单 Python 语法，独立测试也无法证明所有输入正确。上下文、认证、OS 权限和模型更新都可能影响真实执行。没有选择许可证、创建公开仓库或推送。

## 复现命令

进入项目根目录，运行：

```sh
command -v codex
codex --version
codex login status
codex sandbox /usr/bin/true
python3 -B -m unittest -v
```

如未登录，运行 `codex login`。预检通过后运行第一次：

```sh
python3 -B repair_experiment.py --max-calls 3
```

查看终端打印目录下的 `report.json` 和失败轮的 `stderr.txt`。遇到明确环境阻塞立即停止。否则执行第二次，同样最多允许三次调用：

```sh
python3 -B repair_experiment.py --max-calls 3
```

在两个不同的 `experiment/runs/run-*/` 目录各核对 `baseline.json`、`report.json`，以及通过轮次的 `events.jsonl`、`verification.json`、`defect.txt`、`regression.txt` 和 `change.diff`。两次都需从缺陷基线开始，最终执行和验证均成功，且两套独立测试均通过。两次已完成的验收均符合这些条件。

## 手动发布

从项目根目录执行以下命令。若尚未初始化 Git，先运行 `git init -b main`。只暂存发布清单中的文件：

```sh
git add -- .editorconfig .gitignore README.md MVP_RELEASE_REPORT.md \
  run_agent.py run_tasks.py tasks.json workflow.py verifier.py repair_experiment.py \
  test_run_agent.py test_run_tasks.py test_verifier.py test_workflow.py test_repair_experiment.py \
  experiment/fixture/check_shipping.py experiment/fixture/shipping.py evidence/acceptance_summary.json
git diff --cached --name-only
git diff --cached --check
git status --short
```

确认暂存清单后，提交并推送到你已创建且有权限的 GitHub 仓库。将示例 URL 替换为仓库实际地址，已有 `origin` 时先用 `git remote -v` 核对。以下推送命令使用 `main` 分支。

```sh
git commit -m "Prepare Headless SWE Agent MVP release"
git remote add origin https://github.com/YOUR_ACCOUNT/YOUR_REPO.git
git push -u origin main
```
