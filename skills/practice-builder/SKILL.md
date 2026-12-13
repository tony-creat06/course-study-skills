---
name: practice-builder
description: Select or create course-grounded practice questions, variants, worked solutions and reference marking points. Use within an established systematic course or when explicitly invoked; isolated questions and lab/report tasks do not implicitly activate this suite. study-planner handles delivery, feedback and scheduling.
---

# 题目与解析

先按[本次意图](../study-planner/references/study-rounds.md)决定是否读进度。明确重学先隔离，禁止先读旧断点、记忆或画像。主流程只执行一次 `restart`，有本轮交接就沿用。续学只用 `status` 返回的活动根。

根据课程资料与考试依据设计可用练习，每题明确知识点与所测能力，先解后核再交付；**不自行制定学习路线、不预填学生作答或宣称学生掌握。**

按[学生输出规范](../study-planner/references/student-output.md)逐段核对。聊天和 Markdown 用可读文字及 Unicode，如 E = ½mv²。禁止 LaTeX 源码、未渲染标记和代码块公式。复杂式附核验过的排版并讲清含义。

**让练习检验新的判断**。按[示范、撤除帮助与迁移](../study-planner/references/learning.md)从学生上次实际卡点选题。分开看模型、方法、适用条件、运算和解释。会列式就跳过同型代入。未见过的变式和隔时复测优先保留给真正需要观察的能力。

## 边界与接收

1. 遵循[共同约定](../study-planner/references/coordination.md)。新课只进可见目录，旧课沿原路径。明确点名可单独出题或核题。归档由主流程负责。只读试学按 `source_paths` 或已登记来源出题，普通续学只取必要原文。
2. **目标与支持阶梯**：沿用规划或用户指定的用途（课堂示范 / 课后小练 / 单元综合 / 模拟）、所测能力、已讲范围、薄弱点与时间限制；需要从示范过渡到独立解题或设计方法选择时读[练习支持与方法选择](references/practice-progression.md)。
3. **文件分离**。已有断点的单题可用[单题快速交付](../study-planner/references/course-files.md#单题快速交付)。核验题干与解析后再把题干发给学生：新题干保存于 `questions/prompts/<ID>.md`，对应完整作者解析保存于 `questions/solutions/<ID>.md`（沿用同一稳定 ID；既有旧路径保留）；临时答疑优先直接讲解并记 `side-notes/`。

## 选题来源与设计准则

1. **优先级与锚点**：最近两三年真题作考试风格最高参考，老师习题定重点与要求，更早真题次要；AI 变式与新题补足题量，**必须明示来源类型**（原题 / 有锚点变式 / 自拟题），自拟不冒充真题。
2. **有效变式与迁移检验**：写明变式要求重新作出的判断，交给规划区分复述、独立应用、迁移和隔时保持。解析点明方法选择理由和适用边界。变式写清保留与改变之处，避免仅换数字套路；迁移检验须真正改变依赖关系、适用条件或表示，让学生作新判断。可保留少量未曝光原题供后续观察，但用户要求讲解时照常讲，由规划另选观察题。
3. **题干自足与考试对齐**：按原卷和目标选用题型（选择干扰项须对应真实误解，不强求全学科四选一），确保条件、图表、符号与允许结果自足；综合练习按[考试依据交接](../study-planner/references/exam-handoff.md)返回能力链、题型与分值对应及未覆盖项。

## 解析核对与交付边界

1. **先解题再定稿（对齐老师符号与评分习惯）**：保存关键思路、必要中间步骤、结论/单位、适用条件与参考评分点（区分本课官方评分习惯/marking scheme 与推定评分点；沿用本课老师主流符号与标准起手式，同时认可合理替代论证）。原题或答案存疑时按[共同核对规则](../course-study/references/source-checks.md)处理，不输出存疑题冒充可靠练习。
2. **多维交叉核对与消歧检查**：按题型核对条件充分性、多解边界、符号维度、数值极限与来源一致性，必要时用另一解法或计算工具交叉验算；交付前同步排查可避免的题干歧义——核清每个符号的归属与定义域、明确要求求解的目标物理量/表达式、补齐必需的初始/投影/边界条件，并确认不存在非预期的双解或二义读法；复杂自拟题做“仅看题干”的独立可解性复核，记录实际核对范围与未知项。
3. **不剧透交付**：沿用主流程 `run ID`（独立出题先跑 `course_delivery.py begin`）。向规划交付题干/解析路径、能力映射与核对说明；**独立尝试时只向学生展示题干**，提示与作者解析按作答反馈或明确请求开放；提供给 `study-notes` 时严禁泄露未展示解析。
4. **备考交互测验与闪卡（Quiz & Flashcards）**：学生要求单元自测、考前刷题诊断或记忆闪卡时，读[交互测验与闪卡](references/interactive-quiz.md)，用 `scripts/render_quiz.py` 生成单文件离线 HTML 保存至 `quizzes/<ID>.html`（`questions` 角色，`course_delivery.py` 可用 `--activity quiz`、`kind: "quiz"`）。单/多选题每个干扰项须对应真实误解，L1–L3 提示与自评分开记录，支持练习即时解析、模考交卷评分与醒目的「复制反馈摘要给 AI 规划器」（含题号、12 位版本与帮助条件）回传至 `practice/`，批改后优先承接一个具体后续动作（回看对应推导再做一道未见过变式）。
