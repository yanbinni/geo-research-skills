# 从多轮检索到精读候选

在项目目录执行时，将下例的 `litsearch.py` 换成 Skill 中脚本的完整路径。每步另存。只按任务执行需要的步骤，离线处理不会查询 Scholar。新主题检索仍按主文件的 Scholar 约定执行。

## 留档与来源

新检索的 Scholar 片段单独保存在 `snippet`。旧版可能把片段放在 `abstract`，处理历史材料时检查来源，不能仅凭字段非空认定是完整摘要。

每组关键词单独保存 JSON。需要多页时，例如 `search "rural settlement change" --max 150 --page-size 75 --preview 5 --format json --out Q1.json`。检查 `statuses` 中各源的尝试、总数、停止原因和实际取数。达到上限、重复页、失败或部分成功均需明确说明。未列出的源表示未请求或旧档未记载。零命中与失败分开。来源返回数、去重后数量和最终输出数见 `statuses` 与 `audit`，预览不影响保存。

引文扩展可以单独运行。前向找谁引用了种子，后向找种子的参考文献。每源每向独立记录。OpenAlex 前向单页至多 100 条。保留 `edges` 中的种子、方向、来源、当次状态和返回题名。

```powershell
python litsearch.py expand --doi 10.1016/j.rse.2021.112831 --direction both --max 30 --format json --out Q2.json
python litsearch.py merge --offline --input "Q*.json" --format json --preview 5 --out merged.json
```

`merge --offline` 跳过联网补期刊指标。通配符只匹配本轮命中文件，排除旧库、回填文件、合并输出。按文件和 records 数组内从 1 起算的行号追踪 `raw_rows`，在 `origins` 查看原始题名、查询与来源。旧去重逻辑保持兼容，`merge_review` 标出依赖题名的合并，重点复核长题名、版本及研究对象。遇到输入缺失或截断先看 `audit.input_issues`。

## 补全和增量比对

输入为 litsearch JSON。离线回填文件的最小示例为 `{"records":[{"doi":"10.1234/example","abstract":"此处放来源中已有的摘要"}]}`。如有年份、作者列表、题名等字段也可一并保留。

```powershell
python litsearch.py enrich --input merged.json --lookup DOI回填.json --out filled.json
python litsearch.py compare --input filled.json --history "old1.json,old2.json" --out compared.json
python litsearch.py digest --input compared.json --top 60 --sort py
```

有本地回填文件时只用 `--lookup`。需要在线补查时换成 `--openalex`，会将缺摘要条目的 DOI 分批发送到 OpenAlex。优先处理值得读的子集。只补非空缺项，保留原有值及 `field_updates`、`conflicts`。按 `enrichment.counts.filled` 报实际补回数，`remaining` 报剩余缺口。无 DOI、查无记录、仍无摘要与调用失败分开。回填不增加召回。

比对保留输入顺序、旧编号和每个旧库位置。以本轮 `comparison` 为准。overlap 为标识重合，review 为需核实，new 仅代表在指定旧库中未匹配，unknown 表示输入不完整且无确定匹配。单看题名不认定重合。同题异 DOI 另列在逐条 `comparison.review`，核对是否为预印本、数据或关联报告。按标识比对无法判断是否已阅读，也无法据此推断新近发表。无可靠标识时 local 键只在固定快照中定位。

## 转入 Zotero 或精读

```powershell
python litsearch.py export --input compared.json --format ris --only-new --out new.ris
python litsearch.py export --input compared.json --format bibtex --out all.bib
python litsearch.py export --input compared.json --format reading --only-new --out reading.md
```

去掉 `--only-new` 导出全部。两种书目文件选一种导入 Zotero，先抽查作者、版本、特殊字符与无 DOI 条目，避免重复导入。保留来源返回的作者，旧档已截断的姓名无法凭空补回。导出为候选书目，引用前核实缺漏字段，尤其是只有 DOI 的记录。不会直接写入 Zotero 或修改历史库。

精读表按原编号或记录键关联 JSON。先按研究问题分级，填写优先理由与待核问题，阅读原文后再填证据位置和结论。JSON 中可先写入 `priority_reason`、`question`。未评估条目保留待筛，缺摘要标为无法判断。
