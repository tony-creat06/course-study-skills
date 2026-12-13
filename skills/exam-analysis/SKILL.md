---
name: exam-analysis
description: Analyze past papers, marking schemes and current requirements into traceable exam coverage, question styles and topic statistics. Use within an established systematic course or when explicitly invoked; isolated lab/report tasks do not implicitly activate this course suite. Do not create the study schedule.
---

# 考试要求与历年卷分析

先按[本次意图](../study-planner/references/study-rounds.md)决定是否读进度。明确重学先隔离，禁止先读旧断点、记忆或画像。主流程只执行一次 `restart`，有本轮交接就沿用。续学只用 `status` 返回的活动根。

产出规划、教师与出题可共用的可追溯考试依据，保留来源、统计口径与适用边界；**不维护第二套学习计划、不修改课堂进度或学生掌握记录。**

按[学生输出规范](../study-planner/references/student-output.md)逐段核对。聊天和 Markdown 用可读文字及 Unicode，如 E = ½mv²。禁止 LaTeX 源码、未渲染标记和代码块公式。复杂式附核验过的排版并讲清含义。

在分析中区分题目考查的判断和后续计算，指出同表象不同原理、同原理不同表象的真实小问及出处，供后续交错出题。试卷频次不证明学生在哪一步薄弱。

## 边界与范围核验

1. 遵循[共同约定](../study-planner/references/coordination.md)。新课只进可见目录，旧课沿原路径。指定试卷可单独分析。已授权归档的新卷核对 `verify --materials-only` 和版本后用 analyst 更新 exam/。只读原卷用 source_paths 引用。
2. **核对现行要求与来源口径**：沿用已知课程身份、学年与考核形式；分别记录封面日期、适用学年与文件名，明确区分正式真题、mock、练习卷与老师 revision/公式表/评分说明，并在结论中显式区分 **`现年要求` / `某份老师题` / `从讲义改编` / `未核实`**；任何“不考 / 删减”的排除结论均须限定在对应适用学年，不把旧卷或单一年份说明跨学年泛化，也不用近期未考排除必学内容。缺关键信息从材料核对，确实无法判断才问一个问题。

## 逐题理解与统计规范

1. **真实阅读、视觉核对与疑点规则**：按年逐题核对题干条件、小问依赖、公式图示与分值；遇到纯扫描/无文本层或抽取结果可疑错漏的页面，必须直接查看原页视觉核对或重新验算，明确区分“登记范围”与“全文已审阅”。公式/版本存疑或原页不可读时按[共同核对规则](../course-study/references/source-checks.md)处理，不替乱码修出未经确认的版本。
2. **优先顺序与去重统计**：近期两三年真题定风格，老师习题定课程重点，更早真题作次要参考；资料极少时诚实说明证据范围，不编造趋势或押题概率。按[分析数据与统计](references/analysis.md)保留结构化题目 JSON、`exam/profile.md` 与面向学生的 `exam/brief.md`：
   - 宏观分布按大题主要主题去重，小问覆盖可重叠但分值不重复分配，联合考点保留联合分值。
   - 写清统计单位、分母、已分析范围、未分类项与选答结构影响；`scripts/summarize_exam.py` **只对已理解并标注的 JSON 计数**，不自动读 PDF 或判题意，运行后须核对题数/分值并保留未分类项。

## 原子发布与跨模块交接

1. **批次原子发布与资料覆盖凭据**：在课程外准备关联的题目记录、profile、统计与 `exam/brief.md`，并在 `exam/brief.md` 及内部依据中显式声明本次实际纳入分析的资料 ID 与 SHA256（Markdown 使用学生不可见的 `<!-- exam-materials: [{"id":"M-...","sha256":"<64位SHA256>"}] -->` 注释，JSON 使用顶层 `materials` 数组或 `papers[].material_id`/`material_sha256`；仅改排版而不声明新卷凭据不能通过交付核验）。用 `course_records.py bundle --role analyst` 整批提交到 `exam/`，再用 `read-set` 回读同一版本交付；禁止逐个覆盖后宣称整份分析已发布。`brief.md` 只概括已分析范围、题型、能力与缺口，不剧透未展示完整答案或内部审查细节。
2. **交付与复用**：沿用主流程 `run ID`（独立正式分析先跑 `course_delivery.py begin`），完成后交规划刷新入口并运行 `finish`；无新资料或范围变化时直接复用已有有效分析。按[考试依据交接](../study-planner/references/exam-handoff.md)向规划/教学/出题交付带范围的分值线索、能力链例证、`state/define/explain` 参考表达，以及当资料包含官方 `solutions/`、worked examples 或 marking scheme 时提取的**老师解法与评分风格画像**（官方符号约定、惯用起手式与显性采分/扣分点），供教学、出题、批改与 `study-notes` 按真实范围采纳。
