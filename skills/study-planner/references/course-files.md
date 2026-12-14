# 课程资料与可核验交付

首次系统课程、明确新增资料、资料核查和正式课程产出时使用；普通续学不全量扫描资料。这里管理文件与本轮交付，不建立第二份学习计划；课程适用范围先看[启动边界](coordination.md)。

查询 status 或 evidence 时，默认布局可传课程家目录或其下的 `学习产出`。两层都有记录时显式传所需记录根。自定义记录目录直接传准确路径。仅查询支持此简写。写入使用 status 或 restart 刚返回的 root 和 round_token。将 round_token 放进 begin 的请求 JSON；上次任务遗留的令牌不再有效时停止旧任务。查看学生独立作答、帮助条件、变式及隔时表现，按[学习证据](learning.md)运行 evidence。检查通过仅确认交付，不能推断学习结果。

## 可见课程目录

新课程按[身份与存放](coordination.md)使用已确认的可见 `course-home`。有可用绝对路径就直接用它。已确认的历史旧课沿原路径完成 `begin → finish`，不要求迁移或补建假清单。

```text
<可见course-home>/
  资料/
    inbox/          后续新增资料的固定入口
    syllabus/       课程要求
    lectures/       讲义、课件、板书与批注
    transcripts/    原始课堂字幕
    exercises/      老师习题
    solutions/      老师答案与评分说明
    exams/          真题与mock
    revision/       复习讲义、公式表
    textbooks/      教材及摘录
    supplements/    已确认的其他补充材料
    unclassified/   已归档但用途待确认
  学习产出/         默认课程记录根，保留原角色/子目录
    index.html
    index.md
    materials.json
    materials-index.md
    notes/、questions/、exam/等
```

首次告诉用户实际课程目录、资料区、学习产出和inbox的绝对路径。已有课程先读实际路径与历史，不能盲目用新目录替换；全局Skill升级不自动迁移旧课。后来对某门课实际迁移时核对来源、历史和授权，保留稳定ID、原课堂/练习事实及用户修改。

## 交付执行与收尾

主流程对正式课程任务实际调用 `scripts/course_delivery.py`，专业模块沿用同一run ID；独立承担正式交付的模块也采用本流程。内部request由主流程依据本次用户任务准备，不要求学生填表。先声明本轮必须完成的资料与产物，不能等失败后删掉要求来制造通过。

```text
python3 <study-planner>/scripts/course_delivery.py status --root <课程记录根>
python3 <study-planner>/scripts/course_delivery.py begin --course-home <可见课程目录> --root <课程记录根> --activity <setup|intake|lesson|analysis|practice|feedback|quiz|notes|review|aside> --request-json <本轮内部交付要求.json>
python3 <study-planner>/scripts/course_delivery.py finish --root <课程记录根> --run <begin返回的run ID>
```

`status` 为纯只读轻量概览（不写锁文件、不创建元数据目录、不哈希任何原始资料），适合“继续学习”时一键检查是否存在未恢复的记录/移动 journal（存在时在 `recovery_specs` 与 `recovery_actions` 中给出带 `shlex.quote` 转义与绝对脚本路径的独立 `finish` / `abort` 恢复命令；若记录 journal 已进入中止锁则仅提供 `abort`）、固定 `inbox/` 是否有新文件、`exam/brief.md` 与内部明细是否已覆盖全部已登记试卷/习题、`current.md` 中的生效讲法约束（`active_teaching_constraints`）、待回访项（`revisit_items`）与临近考试日期（`exam_dates`），以及当前 `side-notes/`、产物数量与最近一次交付状态；对无 `materials.json` 的历史旧课同样可用。

begin只记录本轮要求与相关文件原版本，不扫描无关资料（`--request-json -` 与 `finish --checkpoint-draft -` 均支持从 stdin 读入）。按对应模块保存实质内容后运行finish，由它核对并刷新索引和可见课程入口；同一run中不要再单独重建索引，以免版本混用。它核对本轮声明的真实文件、哈希及入口链接，不把旧文件存在、空目录或“已安排”当作本轮交付。缺项先由原职责补做再finish；仍有缺项就明确未完成，保留已完成教学和历史断点。笔记仍按已讲范围更新所属章节，不为过检查补造完整章节或学生回答。


内部 `setup` 请求由模块准备。普通教学和练习无需传 `sources`，续学或切轮后带最新 `round_token`。

```json
{"round_token":"<status或restart返回的令牌>","sources":["/绝对路径/本次给出的课程资料"]}
```

核心交付约束（按活动类型）：

- **资料批次（`setup` / `intake`）**：`setup` 默认取 `course-home`，自动要求 `course/materials/course-map/study-plan/current` 五份核心记录；`intake` 未传 `sources` 时只取固定 `inbox/`。普通教学/练习/分析/批改不传 `sources`，不清点整门课。
- **产物声明（`expected`）**：列出相对路径、`kind` 与 `freshness`（`new`/`changed` 拒绝旧文件充数；`reuse` 须匹配既往核验回执与来源版本）。不改变主线进度的任务可传顶层 `keep_checkpoint: true` 或对 `current.md` 标 `freshness: "unchanged"`。
- **授课（`lesson`）** 按[课堂记录与章末笔记](#课堂记录与章末笔记)默认只要求课堂。显式声明的笔记仍须核验。兼容 `allow_deferred_notes: false` 强制同时交付笔记，旧任务按原约定完成。
- **出题与批改（`practice` / `feedback`）**：出新题走 `practice`（同时声明题干 `questions/prompts/*.md` 与作者解析 `questions/solutions/*.md`）；**批改已有题目或回填交互测验反馈统一走 `--activity feedback`**，在 `request` 中传 `question_refs`（支持 `questions/` 与 `quizzes/`；多份反馈通过 `expected[].question_refs`、`question_refs[].feedback_path` 或唯一文件名绑定；每份测验须独立使用一份反馈文件）。普通题按来源核对；测验反馈逐份核对完整 12 位 `quiz_version=<12位哈希>` 与绑定题号（支持独立行、行内、表格或加粗写法，忽略围栏代码与 `>` 引用块）。旧版测验传 `legacy_quiz_version`，模糊/残缺拍照卷或无版本旧卷按 `unverified_quiz_version: true` 均以 `verified_with_pending` 保留原作答为待核对记录，不归入新版题目。
- **其他活动**：`quiz` 要求 `quizzes/*.html`；`review` 要求 `reviews/*.html`；`analysis` 要求 `exam/brief.md` 与内部依据；临时答疑走 `aside` 写 `side-notes/*.md`。

资料移动分类完毕后，先执行下面的资料交接核对，再交给相关教学/分析模块；它只核对本批资料，并实际生成可读的materials-index.md类型/章节索引与资料入口，不要求教学产物提前存在。**`setup` 与 `intake` 两条入口采用同一套核验口径**：按本批资料的 `id` 与 `sha256` 分别报告 `archive_status`（资料归档已完成/尚未完成）与 `analysis_handoff`（考试分析待更新/已更新）。凡本批包含 `exams`/`exercises`/`solutions`，`verify --materials-only` 会在 `required_handoffs` 列出本批资料 ID 与版本；`finish` 会与统计器共用 `exam_provenance.py` 同时核对 `exam/brief.md` 与 `exam/` 内部依据：（1）是否已更新或有匹配的历史覆盖回执，（2）是否包含实质分析正文/条目（先剥离来源注释与 Markdown 标题，再按现有占位词规则拒绝 `待补充`、`TODO`、`placeholder`、仅注释/仅标题、空 `papers: []` 或空 `questions: []`），（3）文件内是否通过 `<!-- exam-materials: [{"id":"...","sha256":"..."}] -->`（Markdown）或 `materials`/`papers[].material_id+material_sha256`（JSON）**显式声明了本批全部新资料 ID 与 SHA256**（允许多个内部明细文件分卷覆盖、合并后覆盖整批，但拒绝同一资料 ID 声明两个冲突的 SHA）——仅改旧简报排版但未声明新卷凭据也会被拦下（没有考试日期也适用，但不要求读完全部试卷）。另外，只要记录根下已存在 `materials.json`，续学未显式传入 `--materials-root` 时会自动采用清单中已登记的资料根，不再默认回退到 `course-home/资料/`。

```text
python3 <study-planner>/scripts/course_delivery.py verify --root <课程记录根> --run <本轮run ID> --materials-only
```

批改时在反馈正文中保留每道题的明确编号与作答记录。每份测验使用单独的反馈文件，同一批次可以核对多份。电子测验优先保留逐题导出行，纸卷记录卷首版本和实际印出的中性编号（`[Q01]`/`[PQ01]`…），普通题在正文标明题号。过往旧记录可用 Markdown `>` 引用隔离。批改写入 `practice/` 后直接执行 `finish`；需要调整主断点时把拟更新的完整实质 Markdown（拒绝空/占位词）保存在课程外草稿并传 `finish --checkpoint-draft <草稿路径>`（或 `-`）。只要本轮反馈无错误（`verified` 或 `verified_with_pending`），`finish` 会先校验草稿与新版 `index.html` 链接，再在同一记录批次原子提交新断点、索引与回执；若反馈存在未通过错误则延迟提交（`checkpoint_deferred: true`）并保留原 `current.md`。

引用外部只读原资料时，可通过 `course_files.py init --materials-access read_only` 建立清单（`--materials-root` 须为已存在目录且与 `--root` 互不包含；单份讲义试学时传其所在父目录，并把 `--root` 放在该目录之外），并用 **`course_files.py register --root <课程记录根> --item-json <条目.json> --expected <SHA>`** 原地登记已有只读资料（不移动、不复制、不在原资料目录建任何子文件夹，从而使 `materials-index.md` 与 `status` 的 `exam_coverage` 同样可用）；也可直接用 `expected[].source_paths` 引用相关原文件。`setup/intake/import` 仅用于拥有归档权限的可写课程（旧清单可通过 `course_files.py set-access --root <根> --access <read_only|writable> --expected <SHA>` 显式迁移）。新建嵌套产出根时给 `init --course-home <课程家目录>`，使读取和导入沿用同一范围。

`finish` 收尾核验要点：
- **原子前置条件**：在回执原子提交的同一课程锁内通过 `write_bundle(..., preconditions=...)` 核对 `materials.json`、已发布索引、本轮交付产物及 `question_refs`；并发修改时保留新内容并返回 `retryable_conflict: true`。
- **本地链接防逃逸核验**：校验本轮 HTML 产物的相对链接与 `#锚点` 是否存在且不逃逸课程根目录（拒绝绝对路径、协议相对路径与软链穿越）。
- **门户与首页布局**：成功时生成带 CSP 头的 `课程入口.html` 与 `index.html`/`index.md`（顶部展示「续学断点」卡片与可选临近考试/待回访提示，随后优先呈现笔记/测验/题解等核心学习产出，资料分类与章节索引可折叠收纳）。失败返回非零与漏项，补做后对同一 `run` 重新 `finish`。

该入口被调用后才有可核验结果；Skill文字、检查器或成功回执不能强迫任意聊天自行调用它。未实际运行不得声称检查通过。验证文件交付不证明数学正确、来源理解正确或学生掌握；教学内容、图像与实际渲染仍按各模块核对。流程评估应查看普通自然语言请求下的实际工具轨迹与文件结果，不只查规则是否存在。

## 可归档批次整理后再教学（单讲义/只读试学见上文）

仅适用于用户要求建立课程资料箱或交出一批待整理资料的场景（若仅指定单份讲义试学或保留原目录只读引用，按上文 `init --materials-access read_only` + `register` 或 `source_paths` 直接起步即可，无需先搬移原资料）。首次先列出用户本次指定全部原始文件与资料目录；只清点这些来源，不扩大到下载目录、主目录或其他课程。使用 `scripts/course_files.py` 初始化资料清单，并移动本批资料到资料区、登记类型和章节索引、建固定inbox；完成该批结果核验后再交给教学、考试分析或题目模块。这里的“全部”是当前已提供批次，不是整学期必须上传齐全，也不是首讲前读完全部正文。

```text
python3 <study-planner>/scripts/course_files.py init --root <课程记录根> --materials-root <可见course-home/资料> --course <课程ID> --source-root <本次指定原资料目录>
python3 <study-planner>/scripts/course_files.py scan --root <课程记录根>
```

begin已返回本批文件路径和SHA时直接复用，不再重复scan。scan仅用于明确的全量核查或独立初始清点，比较文件哈希并报告新增、改动、缺失、可能移位、重复和无法读取项；不代表正文已读。普通“继续学习”不运行这个全量命令。教师整理时抽样正文、目录和必要原页判断类型、版本与章节；低把握文件也移入unclassified并明确待确认，不忽略、不捏造分类。

每份文件归一个主要类型；题答同册只存一份，以用途标签区分。章节以资料ID和页/小节/时间戳关联，不按章复制。模块内部准备条目JSON：

```json
{"path":"/绝对路径/新讲义.pdf","sha256":"<本次检查得到的64位SHA256>","category":"lectures","chapters":[{"chapter":"C01","locator":"第3–8页"}],"inspection":"第1页与目录抽样，C01相关页待读","uses":["教学主线"]}
```

已有条目更正携带原id。定位不明可留空chapters并登记待定位，不猜页码；inspection区分登记、抽样和细读。

```text
python3 <study-planner>/scripts/course_records.py read --root <课程记录根> --path materials.json
# 多份资料推荐一次批量导入（支持 --items-json - 从 stdin 读取 JSON 数组，内部已做整批预检与逐份移动）：
python3 <study-planner>/scripts/course_files.py import-batch --root <课程记录根> --items-json - --expected <materials.json的原SHA>
# 单份资料补充或重新分类时也可单独调用：
python3 <study-planner>/scripts/course_files.py import --root <课程记录根> --item-json <单份文件条目.json> --expected <materials.json的原SHA>
```

import默认执行已授权的移动，外部来源不再一律复制。完成后原位置不留同内容副本；重新分类移动同一规范文件。相同内容复用既有规范文件，同名异内容保留真正不同的版本，不覆盖。每次用返回的新清单SHA继续，来源变化或旧SHA冲突先核对合并。只有用户明确保留只读来源时使用 `--copy`；确实无法移动则报告实际限制和未移动项，不能静默复制后声称已转移。

移动过程中保留原始字节及来源、版本信息，使用恢复journal协调目标文件、登记和源移除。中断或核验失败保留可恢复字节，运行course_files.py move-recover --root <课程记录根> --decision finish或abort明确恢复后回读；不能手删journal绕过未完成状态，也不能只因目标已出现就宣称成功。

`import-batch` 会在改任何文件前对整批条目做完整干跑预检（检查 `id`、SHA、来源根、目标冲突与重分类边界），任一项预检失败则零文件改动。若执行阶段发生磁盘/中断故障或批内检测到 `materials.json` 手工修改冲突，**脚本绝不静默回滚覆写已提交条目或手工修改**，而是输出包含 `completed`、`failed_item`、`remaining_items`、`pending_move_recovery` 与 `last_committed_registry_sha256` 的结构化 JSON：若 `pending_move_recovery` 为真，先运行 `move-recover`——**`--decision finish` 已经移走并登记该故障文件，后续只对 `remaining_after_finish` 重试；`--decision abort` 会恢复该文件，后续对 `remaining_after_abort`（含 `failed_item`）重试**；回读 `materials.json` 取当前 SHA 后再续跑即可。

materials.json是同一文件清单；materials-index.md是派生类型/章节索引；materials.md保留真实用途和阅读范围，不被索引覆盖。教师把关键对应写回materials/course-map。字幕按[ASR规则](../../course-study/references/transcripts.md)保留原话和定位。

## 后续新增与针对性检查

以后把新增资料放入实际 `资料/inbox/`，或在聊天中指出具体文件。前台需要处理资料时轻量列举这个固定入口，或直接使用用户给出的新增批次，然后只检查该批文件、登记及受影响产物。不自动遍历和哈希全部资料；没有后台监控。文件直接放入某个类型目录时，也可明确指出该批路径接收，无需先复制回inbox。

新附件和工具下载的资料进入同一移动流程；保留原附件路径，不扫描整个附件/下载目录。首次未覆盖的新来源先以共同助手带原SHA合并source_roots，保留原清单和未知字段，再仅处理指定批次。用户明确要求全量查漏或来源审计时才运行scan并说明范围。

新增不使旧分析全部失效。内容未变而路径改变只更新定位；实际内容改变/缺失时按资料ID、版本和原页引用检查相关分析/笔记，由原职责更正受影响部分。没有依赖证据就保留待核对，不把文件检查冒充分析复核。历史教学、作答、提示和计划历史继续保留。

## 学生产出区域与导航

以下位置相对于课程记录根；新课程默认在可见course-home的学习产出中，原角色保持：

| 位置 | 用户查找什么 | 维护者 |
| --- | --- | --- |
| index.html、index.md | 可点击总入口、资料入口和未生成状态 | 规划 |
| materials-index.md | 同一资料的类型与章节定位 | 规划派生 |
| lessons/ | 实质课堂原记录 | 教师/主流程 |
| notes/（主要chapters/；lessons/可选；exports/按需） | 完整章笔记、完成课程后的整课整理与按需PDF | 笔记模块 |
| questions/prompts/、questions/solutions/、quizzes/ | 对应稳定ID的题干与作者解析，以及备考交互测验/闪卡 HTML | 题目模块 |
| practice/ | 实际作答、帮助与反馈 | 规划 |
| reviews/ | 已做题或已展示解析的阅读集 | 规划 |
| exam/brief.md | 实际范围、知识点、题型、能力和缺口的简报 | 分析模块，与证据同批更新 |
| exam/其余记录 | 内部逐题标注、能力链、统计及核对依据 | 分析模块 |
| transcripts/ | 字幕理解、疑点及原始定位 | 教师/主流程 |

章笔记沿用v3连贯完整正文及精简/回忆视图，按课反馈积累，不退回最终公式清单或为每课强建独立笔记。notes角色只维护notes，计划/证据留原维护者。内部详细分析也在该课程目录，不写进全局Skill代码目录。

总览只直接链接真实exam/brief.md；未知含答案的旧questions合并记录和未展示作者解析不进入题干入口。作者解析按实际反馈/明确请求开放，文件生成不等于学生已看过。旧课堂、题目路径不批量改名或复制成第二套学习档案。

活跃run由finish刷新总入口。以下命令仅供没有活跃交付任务的单独导航维护：

```text
python3 <study-planner>/scripts/course_records.py read-set --root <课程记录根> --paths materials.json index.md index.html materials-index.md
python3 <study-planner>/scripts/course_files.py index --root <课程记录根> --expected-manifest <materials.json的SHA> --expected-targets-json <入口目标SHA.json或->
```

目标JSON为 `{"index.md":"absent或原SHA","index.html":"absent或原SHA","materials-index.md":"absent或原SHA"}`。保留用户修改，冲突先回读合并；不能换上新SHA后覆盖未经合并的批注。手工索引也须遵循共同写入保护。只有用户明确索要全部作者解析时才用 `--show-solutions`，它不能表示仅开放某一道题。

交付回复给出真正移动数、去重/待确认/未移动项和影响范围，附inbox绝对路径链接、本轮可见笔记、题干、分析简报及总入口链接。未发生的任务不凑产物；已声明但缺少的产物明确未完成，先补做再复查。尚未生成的栏目可以显示状态，不能用空文件或空目录冒充交付。

登记损坏时停止覆盖并指出位置，保留原字节和备份；不得重置清单或静默丢条目。共同记录写入器只核验角色、语法与版本；文件交付检查不能代替语义和内容核对。

参考方法：[Superpowers交付前验证](https://github.com/obra/superpowers/blob/main/skills/verification-before-completion/SKILL.md)强调以刚执行的证据支撑完成声明；[Anthropic长任务harness](https://www.anthropic.com/research/effective-harnesses-for-long-running-agents)区分首次初始化与增量工作。本流程采用相应方法，不引入这些项目作为运行依赖，也不以其测试代替本课程验收。

## 课堂记录与章末笔记

普通课在开讲前以当前令牌和材料声明下列 `lesson` 请求。用实际课节路径和材料 ID 或课节 `source_paths`。沿用当前 `run`，不重复启动。断点默认纳入核验。

```json
{"round_token":"<当前令牌>","material_ids":["<本课材料ID>"],"expected":[{"path":"lessons/L01-01.md","kind":"lesson","freshness":"new"}]}
```

**日常只生成聊天里的一份课。** 课堂从内容开始，开发进度另放。只有图能帮助判断时才配图，范围限于正在讲的这一步。学生明确说已看过额外材料，就从他指出的地方接。断点只记实际讲到哪里、留下了什么问题。听过和看过都不能代替独立作答。

优先从当前授权的会话取得对应轮次唯一的最终回复，避免重写。若发送后才能取得，下一轮先按当前意图核对轮次与授权，再归档上次回复。未核对前保留旧正式断点。只聊不存、明确重学或撤回授权时，不取旧回复。无法取得原文时，在当前对话按实讲处继续，说明归档限制，不要求学生手工找导出路径。若学生要即时文件，可直接交付一份能独立阅读的完整课堂稿，聊天要求的推理仍要讲全。未经比对不声称逐字一致。

用 `archive_lesson.py --root <活动根> --run <本次run> --reply-file <单条教学回复.md>` 保存，标准输入可用 `-`。只传一条对应的助手教学正文，禁止自行扫描宿主目录、猜测最近会话或整段导入。默认写入后即核对全文，另加 `--check` 仅比对。允许将聊天公式定界符转成 Markdown，行内式只去掉定界符内侧空白。引用块内的多行展示式须移到引用外，避免误读大于号。核对成功再更新断点并 `finish`。重试先读回，冲突时保留手改。

单条归档使用新的 `lessons/L01-01.md`，后续段落沿用课节 ID 和递增段号。更新已有课节时按[版本写入约定](coordination.md#写入与恢复)合并。同课多轮用稳定课节 ID 与段落标识，读最新版本后合并，重试先查已存段落，勿重复追加。正文不包含预先编出的学生回复、未讲预告或私下推测。断点只写实讲边界、待解步骤与下一步，给出真实续学链接。正式下课再给接续信息，课堂中间的提问留给学生。临时答疑 `aside` 只写 `side-notes/`。只聊不存不启动交付。

最后一课 `finish` 成功后，按计划确认章末（无章界时用计划的单元结束信号）。独立启动 `notes` 汇编该章，提前索取时按实讲范围整理。失败保留已核验课堂、断点和待补项，在本次能力范围内修复重试，不承诺回复后后台继续。

延后编译的课节随成功交付进入 `deferred_notes`，回执为 `verified_with_pending`。读取 `status`，按课程映射找到所属章，把缺的讲解实质合入 `notes/chapters/*.html`。用笔记生成器把对应 `lessons/*.md` 的课程相对路径、`course-study` 与准确 SHA256 放入 `sources`，在涉及的小节声明 `source_refs`，覆盖清单须把该课节实际映射到已纳入或合并的项目（未解决或省略的条目仍保留提醒），核对正文后按 notes 或 lesson 交付。不得只添加来源凑齐记录。成功交付后复查 `status`；不匹配或无关版本不会清账。历史旧版未登记的暂缓课节不自动推测。

每轮新增或更新的学生文本与网页都执行[统一输出检查](student-output.md)。历史归档原文和未改动的断点保留。页面通过只表示本轮程序检查通过，仍需查看实际渲染、数学关系与来源。

## 单题快速交付

适用于有 current.md 的课程，每次只处理一道新 Markdown 题或它的一次新反馈。按原流程读取本轮 status 与 current.md。把以下 JSON 输入 `python3 -B <study-planner>/scripts/submit_task.py --course-home "$HOME_DIR" --root "$ACTIVE_ROOT" --input -`。也可指定 JSON 文件。脚本代办 begin、按角色写入、回读、核验并通过 finish 提交断点和首页。

- 共用字段为 `round_token`、`checkpoint_sha256`（读到的 current.md 哈希）、`checkpoint`（完整新断点 Markdown）、`id`（如 Q02）。有需要落实的待回访项时加 `review_ids`，如 ["R01"]。回执的 review_ids_checked 要包含它。把复选框写在“### 待回访”下，格式见[轮次规则](study-rounds.md)。
- 新题另给 `prompt` 和 `solution` 两个完整 Markdown 字符串，以及 `source_paths`（所用原文或本轮课节的绝对路径数组）。两份文件分别写到 questions/prompts 和 questions/solutions，以题号命名。先收齐 verified、question_sha256、checkpoint_sha256，才向学生发题干。保留两个哈希用于下一次提交。
- 批改另给 `question_sha256`、`attempt`（如 01 的字符串）和 `feedback`（包含题号、实际作答、帮助程度和批改的完整 Markdown，可附[学习证据](learning.md)）。写入 practice/Q02-01.md。每次新尝试用新编号，不能覆盖首次尝试。
- 失败时检查错误与 run，部分文件可能已保存。用原 run 修复后重试 `course_delivery.py finish --root "$ACTIVE_ROOT" --run "$RUN" --checkpoint-draft "$DRAFT"`。版本冲突先重读合并。多题、测验、修改已有文件和没有断点的首课仍用常规流程。单题脚本不负责生成答案或自动给分。
