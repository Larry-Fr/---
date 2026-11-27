---
name: paper2cn-evidence
description: 将 PDF、JATS/出版商 XML 或纯文本论文按指定范围翻译为带证据定位的中英文对照。使用坐标感知 PDF 提取、JATS locator、外部术语表、独立 scope 清单、分批断点、机械审计、语义复核绑定和 result.json 生成器；适用于需要保留上下标、交叉引用、图表说明、术语一致性与不确定性的科研文献翻译任务。
---

# paper2cn-evidence

**版本：1.2.1（以 `scripts/littrans.py --version` 为准）**

## 1. 用途与边界

本 Skill 将科研论文转换为可回查的中英文对照及 `result.json`。确定性脚本负责 PDF/JATS 提取、句级编号、scope、分批、状态合并、机械审计、文档组装和结果生成；Agent 负责阅读原文、术语决策、实际翻译、视觉核对与语义复核。

- 不调用外部翻译 API，不使用正式案例答案，不编造无法辨认的文字。
- 无文字层 PDF 必须明确报错并提示 OCR，不得把文件名或猜测当作原文。
- `coverage` 只表示指定分母下的流程覆盖，不表示翻译正确率。
- 由 `fig:`、`role:` 等结构选择器解析出的覆盖范围，**不是独立合约句清单**。只有任务提供的外部 `expected_sentence_ids` 才能将 `coverage_is_independent_contract` 置为真。
- 机械审计通过不等于语义正确；语义复核有记录也不等于双盲质量评价。

## 2. 环境与资源

运行时通常位于 `/skills/weekly-skill`。以下命令将 `<SKILL>` 替换为该实际路径；不要假定当前工作目录固定。

依赖：

- Python 3.10+，脚本仅使用标准库。
- PDF 需要 Poppler `pdftotext -bbox-layout` 与 `pdftohtml -xml`：前者提供 block/line 与栏序，后者提供 span 级字号、基线及粗体/斜体。缺少后者时回退到词级 bbox，并在 source/audit 中明确警告词内上下标不保证。
- JATS/XML 与纯文本不需要外部程序。
- 不需要安装 PyMuPDF、OCR 库或翻译 SDK。

主要资源：

- `scripts/littrans.py`：CLI 主程序。
- `scripts/jats.py`：JATS 结构解析与 locator。
- `scripts/pdf_layout.py`：PDF 坐标、栏序、视觉行聚类、span/font 上下标与粗斜体候选。
- `scripts/selftest.py`：合成对抗回归，不读取正式案例。
- `references/formats.md`：source、scope、译文、review、result 格式。
- `references/review-checklist.md`：逐句复核清单。
- `assets/`：仅为结构模板，不是已完成的审校或答案。

## 3. 命令总览

```bash
python3 <SKILL>/scripts/littrans.py inspect --input-dir /input
python3 <SKILL>/scripts/littrans.py prepare INPUT --work WORK [--case case.json] [--scope SCOPE] [--glossary GLOSSARY] [--output OUTPUT]
python3 <SKILL>/scripts/littrans.py record --work WORK --batch B0001 --translations B0001.out.jsonl
python3 <SKILL>/scripts/littrans.py audit --source WORK/source.json --translations WORK/translations.jsonl --terminology WORK/terminology.json --review WORK/review.json --out WORK/audit.json
python3 <SKILL>/scripts/littrans.py assemble --source WORK/source.json --translations WORK/translations.jsonl --out OUTPUT/bilingual.md
python3 <SKILL>/scripts/littrans.py finalize --source WORK/source.json --case case.json --out OUTPUT/result.json
python3 <SKILL>/scripts/selftest.py
```

`build` 与 `finalize` 都会基于当前 source、translations、terminology、review 和 scope **重新审计**，不会复用旧的绿色结果。`finalize` 额外拒绝未完成状态与未解决的合约字段。旧 `--audit` 路径仅指定本次审计输出位置，不是可信任缓存。

审计退出码：

- `0`：覆盖、机械检查与绑定后的语义复核均满足 finalize 条件。
- `2`：存在未解决的机械错误或警告。
- `3`：机械检查通过，但覆盖或语义复核尚未完成。

## 4. 标准执行顺序

### 4.1 先读真实任务与合约

读取 `/input/case.json`、完整 `task.md`、真实论文和给定术语表；确认是 PDF、JATS/XML 还是纯文本，明确指定范围、输出字段与人工确认要求。

```bash
python3 <SKILL>/scripts/littrans.py inspect \
  --input-dir /input --out /app/work/inspection.json
```

`inspect` 的 `task_excerpt` 只是检查辅助，不能替代阅读完整任务。所有后续 `case.json` 均使用真实输入文件。

### 4.2 先表达 scope，再提取

结构选择器示例：

```text
fig:g001,g002
table-wrap:t001
locator:body/sec[2]
role:caption
page:3
page:1-4
section:Abstract
id:S000001
```

短的 `g001`、`t001` 会在全文 XML ID 中按点号或连字符后缀解析（如 `.g001`、`-t001`），并按实际 locator 区分 fig/table-wrap；不存在或有歧义时直接失败，不会静默扩大范围。`role:caption` 同时选择 `caption` 与 `caption_title`。优先使用出版商完整 ID。

若任务直接提供独立句 ID 清单，使用 JSON：

```json
{
  "selectors": ["fig:g001,g002"],
  "expected_sentence_ids": ["S000037", "S000038"],
  "coverage_basis": "external_expected_sentence_ids",
  "source": "case.json/output_contract"
}
```

清单必须唯一。`prepare` 和 `audit --scope` 均接受选择器字符串或 JSON/TXT 文件。`scope.json` 记录请求选择器、解析后的 ID、范围外 ID 与覆盖口径。

### 4.3 `prepare`：提取并立即写结果骨架

PDF：

```bash
python3 <SKILL>/scripts/littrans.py prepare /input/paper.pdf \
  --case /input/case.json --work /app/work --output /app/output \
  --budget 64 --deadline 900 --throughput-threshold 30
```

JATS 图注局部范围：

```bash
python3 <SKILL>/scripts/littrans.py prepare /input/article.xml \
  --case /input/case.json --scope 'fig:g001,g002' \
  --glossary /input/glossary.csv \
  --work /app/work --output /app/output
```

产物：

- `source.json`：句 ID、段落 ID、locator、章节、角色、原文、提取指纹与异常信息。
- `sentences.jsonl`、`batches/B*.json`、`batch_plan.json`。
- `translations.jsonl`：参考文献、首页元数据等默认 `retained_source` 记录已写入；它们仍保留在 source/result 中，但不占用模型翻译批次。
- `scope.json`（有 scope 时）。
- `terminology.json`（有外部 glossary 时）。
- **`OUTPUT/result.json` 骨架**：流程开始即写入，`status=partial`，避免到时无正式结果。
- `translator_state.json`：断点状态。

默认保留策略由 `source.retention_policy` 明示：`reference`、`metadata`、`running_header` 整段保留，参考文献不按句切碎。`bibliography_retained_sentence_ids` 与 `post_reference_*_ids` 分开报告；参考文献后的附录必须进入翻译批次，任何 post-reference 自动保留都会产生 `post_reference_auto_retention` 硬错误，不能用 coverage 掩盖。若任务明确要求翻译参考文献，使用 `--translate-references`，此时参考文献进入批次且长记录规则重新生效。`batch_plan.json` 同时检查请求数与估算中文输出速度；`throughput_budget_warning=true` 表示超过 `--throughput-threshold`，不是实测超时。

`result_skeleton` 保存为绝对路径，避免从不同工作目录执行 `record` 时写错交付位置。

重新运行 `prepare` 会使旧译文、旧审计和旧复核失效；这些文件被移为带时间戳的备份，不得继续当作当前版本的证据。

### 4.4 检查提取异常，不以覆盖率掩盖

翻译前检查：

- `low_text_pages`：需要原 PDF 视觉/OCR 核对。
- `excluded_blocks`：仅限位置带中的重复页眉页脚或几何重叠块；审计会要求确认。
- `extraction_stats.unsupported_containers`：全文模式下为硬错误，局部 scope 下也必须显式处理警告。
- `requires_manual_segmentation` 与 `subsentence_units`：长记录必须逐源单元映射，未知或重复 unit ID 会失败。
- JATS `<caption><title>` 以 `role=caption_title` 和 `/caption/title` 独立保留；`<monospace>/<underline>/<sc>/<named-content>/<inline-formula>/<tex-math>` 分别保留为 `<code>/<u>/<sc>/<span data-type>/<inline-formula>/<tex-math>`，标签边缘空格不得吃掉。文本节点中的 `& < >` 使用实体表示，literal `&lt;` 不得变成伪标签；`<alternatives>` 只选 TeX 首选分支，不把 MathML 重复拼接。
- PDF 使用 pdftohtml span 的字号、垂直中心与字体识别 `<sub>/<sup>/<i>/<b>`；同一 block 中垂直重叠的伪行先聚类，span 纯文本与 bbox 字符多重集不一致时回退。日期、逗号后的图内数字与部分堆叠分式有保守抑制，但公式、表格和私用区字符仍必须回看原 PDF。`pdf_span_backend_status` 不是 `poppler_pdftohtml_spans` 时审计给出警告。
- 首页元数据与章节标题为启发式角色；`ABSTRACT—`、`Abstract:` 等大小写/分隔符可识别，References 后的全大写、字母编号和无编号附录标题需抽查 `content_region=post_reference`。
- PDF 连字会归一化；只有内置常见词白命中的换行断词才删除连字符（如 classification/refinement），其余保守保留，避免把 `well-known` 错并为 `wellknown`。

### 4.5 先锁术语，再翻译

外部 CSV 列：

```csv
source,target,aliases,forbidden_target
credible interval,可信区间,credible intervals,置信区间
confidence interval,置信区间,confidence intervals,可信区间
```

`aliases` 与 `forbidden_target` 多项用 `|` 分隔。JSON glossary 也可使用。任何缺 source/target 的行都会带行号报错，不会静默丢弃后仍宣称完整锁定。

无外部词表时，Agent 根据真实原文编写 `terminology.json`，至少包含 `status`、`terms[].source`、`target`、`aliases`、`source_evidence`。复核所有条目标记 `status=locked` 后才可审计。确实无需术语时，必须显式写 `allow_empty=true`；空的 `locked` 词表默认拒绝。复数、连字符与大小写匹配由脚本处理；易混术语使用 `forbidden_target`，但同一句话合法同时出现两个术语时不会仅因另一术语出现而误报。

### 4.6 分批翻译并用 `record` 合并

每个批次文件给出精确 ID、原文与约束。译文 JSONL 每行：

```json
{
  "sentence_id": "S000001",
  "status": "translated",
  "target_text": "实际中文译文"
}
```

`status` 必填，取值：

- `translated`：有实际中文译文。
- `uncertain` / `untranslated`：必须填写 `uncertainty.reason` 与 `source_locator`，不计入完成覆盖。
- `retained_source`：仅限 reference/metadata/running_header；目标为空时结果与组装自动回退到原文，非空则必须逐字等于原文。

合并：

```bash
python3 <SKILL>/scripts/littrans.py record \
  --work /app/work --batch B0001 --translations /app/work/B0001.out.jsonl
```

缺句默认拒绝；只有明确保存部分检查点时才用 `--allow-partial`。`record` 更新断点，并立即把当前全部译文增量回写到 `prepare` 的正式 `result.json`，状态仍为 `partial`，审计字段明确标为尚未重算；因此超时前不会只留下空壳。可用 `record --output` 显式改写到另一结果路径或目录。`record` 不代替审计和 finalize。

有硬时限（例如 900 秒）时，顺序必须是：先按批完成翻译并逐批 `record`，全部批次入盘后再写 `review.json`、审计和 finalize；不得先写复核表格再翻译。`batch_plan.json` 的 `throughput_budget_warning=true` 表示按当前 scope 无法在 deadline 内完成，应先缩小范围或分批交付，禁止跳句、删句或用自我分母掩盖缺口。

长记录的每个 `subsentence_units` 都必须对应：

```json
{
  "source_unit_id": "S000123:U01",
  "target_unit": "该源单元对应的完整中文"
}
```

将这些条目放在该句的 `subsentence_map` 数组中。仅填写任意非空文本、虚构 unit ID 或重复 ID 均不能获得子句覆盖。

### 4.7 逐句语义复核并绑定提取指纹

`review.json` 必须含当前 `source.json` 的 `extraction_sha256`。该指纹绑定句 ID、locator 与原文；换论文、改提取或重编号后，旧复核不能复用。

每个非 reference/metadata/running_header 句：

```json
{
  "sentence_id": "S000001",
  "back_checked": true,
  "semantic_roles_checked": true,
  "issues": []
}
```

回译核对否定、限定、比较关系、数字与单位归属、术语、引文、上下标、交叉引用及不确定性。完整清单见 `references/review-checklist.md`。

只有标记 `waivable=true` 的 warning 可通过 `resolutions` 解决，且必须提供精确 `issue_id`、至少 20 字符的 `resolution`、非空 `evidence` 与 `reviewed_by`。术语、数字、引文、上下标、语言比例等硬错误不能靠文字豁免。`resolved_warning_count` 与 `clean_pass_without_resolutions` 分开报告。

### 4.8 审计、组装与 finalize

```bash
python3 <SKILL>/scripts/littrans.py audit \
  --source /app/work/source.json \
  --translations /app/work/translations.jsonl \
  --terminology /app/work/terminology.json \
  --review /app/work/review.json \
  --out /app/work/audit.json

python3 <SKILL>/scripts/littrans.py assemble \
  --source /app/work/source.json \
  --translations /app/work/translations.jsonl \
  --out /app/output/bilingual.md

python3 <SKILL>/scripts/littrans.py finalize \
  --source /app/work/source.json \
  --case /input/case.json \
  --out /app/output/result.json
```

`audit.json` 分别报告：

- `in_scope_coverage`、`translated_char_ratio`、`uncertain_ratio`；
- `subsentence_coverage` 与源 unit 映射；
- `coverage_basis`、`coverage_is_independent_contract`；
- 机械检查、语义复核、已解决警告和最终 ready 状态；
- 当前输入哈希与提取指纹绑定。

数值审计比较归一化后的数值、单位与序数属性，支持英文数词、千分位、`300k`、常用中文数量词及 billion/million/thousand 与 亿/万/千换算。自然语序重排不单独报警；数值—单位绑定交换为硬错误。无明确数量结构的 `one/two` 和“一种/下一步”等话语用法不做严格数值断言。`Eq. (2)`/`式（2）`、`Smith et al., 2020`/`Smith 等，2020` 可对应，含大量模型名的中文不按固定 CJK 比例误判。

内联审计用栈检查闭合，并比较标签、属性和嵌套深度序列；保留原文且被移到 `<i>/<b>` 外的 Latin 锚点会报可豁免的 `inline_markup_anchor_delta` warning。sub/sup/xref 仍比较内容或 rid。`<b>bold text</b> → <b>粗体文本</b>` 是合法翻译，因此 i/b 不做跨语言内容相等断言；完全改写且没有保留锚点的情况仍需语义复核。

`assemble` 对缺句、空译文、`uncertain`、`untranslated` 和非法状态均返回部分结果并非零退出。`finalize` 只有在重新审计满足条件、合约字段全部解决时才写 `status=complete`。

### 4.9 保留任务特有的合约字段

生成器保留 `case_id`、原始 `output_contract` 必填字段及一组标准字段。默认只保留一份 `translations` 和 `audit_summary`；`translation/sentences/glossary/review/audit` 等同义键仅在合约明确必填时生成，其中 `audit` 也只含 summary。无法自动知道的任务特有字段保持 `null` 并列入 `unresolved_contract_fields`，不会编造。译文行中的空定位与空不确定性字段省略，以控制大论文结果体积。

用真实任务值补充：

```bash
python3 <SKILL>/scripts/littrans.py finalize \
  --source /app/work/source.json --case /input/case.json \
  --values /app/work/contract-values.json --out /app/output/result.json
```

`--values` 只能提供生成器不知道的合约字段；`status`、`translations`、`audit`、`coverage` 等生成字段禁止覆盖。显式 JSON Schema `required: []` 会被正确视为无必填项。

## 5. 最小可运行示例

使用合成纯文本，不涉及正式案例：

```bash
python3 <SKILL>/scripts/littrans.py prepare \
  <SKILL>/examples/minimal/input.txt \
  --work /tmp/paper2cn-minimal \
  --glossary <SKILL>/examples/minimal/glossary.txt

python3 <SKILL>/scripts/littrans.py prepare \
  <SKILL>/examples/minimal/input.txt \
  --work /tmp/paper2cn-minimal-scope \
  --scope <SKILL>/examples/minimal/scope.json

python3 <SKILL>/scripts/selftest.py
```

之后读取 `/tmp/paper2cn-minimal/batches/B0001.json`，实际翻译、锁定术语、复核并执行第 4.6–4.8 节。模板中的 draft/false 状态不能直接通过审计。

## 6. 异常处理

| 异常 | 行为与处理 |
|---|---|
| 无 `pdftotext` | PDF 明确失败；XML/纯文本仍可运行。安装 Poppler，不伪作 PDF 提取。 |
| 无 `pdftohtml` 或 span 解析失败 | 回退到 bbox 词级文本并产生 `pdf_span_backend_fallback` 警告；词内真实上下标不作保证。 |
| 参考文献后内容仍被自动保留 | `post_reference_auto_retention` 硬错误；修正附录/章节分类，不得直接 finalize。 |
| 无文字层或低文字页 | 不编造内容；视觉检查/OCR 后再运行。 |
| XML 非 JATS、无法解析或多文章 `article-set` | 明确失败；一次处理一篇文章，避免静默漏文。 |
| scope 为空、ID 重复或图 ID 歧义 | 失败并列出候选；修正清单，不扩大分母。 |
| glossary 行缺字段或空 locked 词表 | 带行号失败；修复源词表，或复核后显式 `allow_empty=true`。 |
| JSON 数组误作 JSONL、重复 ID | 给出格式、行号与首次重复行；改为每行一个对象、每个 ID 一次。 |
| 批次缺 ID、重复 ID | 默认拒绝写入；核对批次后重试。 |
| `status` 缺失 | 审计硬错误；显式填写合法状态。 |
| 旧复核指纹不匹配 | 语义复核无效；按当前原文重新复核。 |
| 长记录映射缺 unit、重复或未知 unit | 子句覆盖失败；按 `subsentence_units` 逐项补齐。 |
| 合约字段未解决 | `finalize` 保持 partial 并非零退出；提供真实 `--values`。 |
| 预算不足 | 查看 `batch_plan.json` 估算；按任务 scope 与优先级执行，不静默删句。 |

## 7. 已知限制

- PDF 栏序、续接和上下标来自 bbox+span 启发式。受控真实字号/基线样本可恢复词内上下标，但复杂公式、图内文字、堆叠分式、表格和扫描页仍需视觉复核；不是完整版面或公式语义理解器。
- 否定、限定、语言比例、数字绑定与作者—年份引文检查是风险提示规则，不能证明语义等价，也不能覆盖所有自然语言表达。
- 数字检查仅覆盖已实现的数词、千分位、常见单位与明确换算规则；无单位数词采用保守过滤，复杂分数、主体共指和未知单位仍需人工证据。
- 换行断词与词内连字符无法仅靠坐标可靠区分；脚本仅对白名单常见词去连字符，其余保留，仍需按原 PDF 校对。
- 长文可能接近模型请求和时间预算；`batch_plan` 中速度与请求数均为规划估算，不是实测性能。
- 语义复核记录是审计证据，不是独立双盲翻译质量评分。
