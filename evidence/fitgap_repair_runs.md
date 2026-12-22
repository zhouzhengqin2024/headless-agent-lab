# FitGap 真实修复运行记录（脱敏）

两次运行都在普通 Mac 终端执行 `applications/fitgap/repair_fitgap.py --max-calls 3`，
源仓库提交均为 `515c6d28e5546aa0a175bcd1f9adba4d1186aea7`。本地路径已删除，原始事件日志未发布。

## 结果对比

| | 第 1 次（2026-11-29） | 第 2 次（2026-12-20） |
|---|---|---|
| 验收测试 | 4 项（初版） | 5 项（新增隐藏用例） |
| 修复前验收 | 失败 2 项 | 失败 3 项 |
| 修复前回归 | 355 项通过 | 355 项通过 |
| Codex 调用 | 1 / 上限 3 | 1 / 上限 3 |
| 修复后验收 | 4 项通过 | 5 项通过 |
| 修复后回归 | 355 项通过 | 355 项通过 |
| 总耗时（含两轮回归测试） | 123.7 秒 | 162.1 秒 |
| 结论 | 通过，但补丁只列出示例标题（过拟合） | 通过，补丁按规则识别标题行，可推广到未见过的标题 |

## 第 1 次补丁：逐个列出示例标题

```diff
+    'UK',
+    'US',
+}
+
+JOB_SECTION_HEADINGS = {
+    'about us',
+    'key responsibilities',
+    'requirements',
+    'what we offer',
 }
@@
     for fragment in split_candidate_fragments(text):
+        if normalise_skill_key(fragment) in JOB_SECTION_HEADINGS:
+            continue
```

人工审查时用 QUALIFICATIONS、BENEFITS、ABOUT THE ROLE、行内 `REQUIREMENTS: Python, SQL`
测试，仍被识别为技能。据此在 `acceptance_test.py` 中加入代理看不到的 `HeldOutHeadingsTests`。

## 第 2 次补丁：按规则识别标题行

```diff
+LOCATION_ABBREVIATIONS = {
+    'UK', 'GB', 'US', 'USA', 'EU', 'EEA', 'UAE', 'AU', 'NZ', 'CA',
+    'EMEA', 'APAC', 'LATAM',
+}
+
+# A heading can occupy a whole line or precede content after a colon.
+# Keep short standalone acronyms and delimited lists such as "GDPR, SAP".
+SECTION_HEADING = re.compile(
+    r'^[A-Z]+\s*:|'
+    r'^(?:[A-Z]{6,}|ABOUT|PERKS|PAY|[A-Z]+(?:\s+(?:[&/-]\s+)?[A-Z]+)+)\s*(?::|$)'
+)
@@
     for fragment in split_candidate_fragments(text):
+        fragment = SECTION_HEADING.sub('', fragment, count=1).strip()
+        if not fragment:
+            continue
         for match in re.finditer(...):
             term = match.group(0)
-            if term.upper() not in GENERIC_ACRONYMS:
+            if term not in GENERIC_ACRONYMS and term not in LOCATION_ABBREVIATIONS:
```

## 第 2 次补丁的复核

把补丁套到 FitGap 副本上另行检查：

- 未出现在任何测试中的标题 NICE TO HAVE、OUR CULTURE、HOW TO APPLY 不再被识别为技能。
- 句中的 SAP、GDPR 和列表行 `AWS, GCP, SQL` 仍被识别。
- 5 项验收和 355 项回归重跑通过。
- 已知副作用：单独成行的长缩写（如 `KUBERNETES`）会被当作标题丢弃；
  行首的 `GDPR: required` 中的 GDPR 也会丢失；`CA`（加拿大）与同名缩写无法区分。

## 结论与边界

- 隐藏测试集让代理从"背示例"变为给出可推广的规则，证明独立验收层能发现并纠正过拟合。
- 两次都是首轮通过，真实模型失败后靠反馈重试的效果仍未验证。
- 测试全部通过不代表没有缺陷，上面的副作用可作为下一版验收测试的反例。
- 补丁尚未合入 FitGap 主分支。
