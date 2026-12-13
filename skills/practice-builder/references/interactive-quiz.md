# 交互测验与记忆闪卡（Quiz & Flashcards）

正式测验必须在本轮根目录用受保护参数重新生成。相同题目跨轮次会得到不同版本号和浏览器存储键。旧版本反馈不可通过旧卷别名套用到本轮，未能核对的作答不更新掌握状态。

当学生需要单元自测、考前刷题诊断或概念主动回忆卡时，由 `practice-builder` 准备符合课程来源与真实考试依据的内部 JSON，并通过 `scripts/render_quiz.py` 渲染为单文件离线 HTML（`quizzes/<ID>.html`）。

## 设计原则

1. **来源严格锚定（Source-Grounded）**：每道题必须标注 `origin`（`past-paper` / `teacher-exercise` / `variant` / `self-authored`）与 `source`（具体原卷年份/题号/讲义页码），可选 `citation_excerpt_html` 提供原文依据摘录，支持顶层 `note_href` 及逐题/逐卡可选 `note_href`（覆盖顶层，供跨章综合测验与闪卡各自回链至对应章笔记）+ `note_anchor` 一键跳转回对应章笔记。
2. **真题误区干扰项（Diagnostic Distractors）**：选择/多选题每个选项都配 `rationale_html`，错误选项可附 `misconception` 说明常见误区（如符号漏负号、忘记归一化常数、把驻值当最小值），供诊断报告汇总。
3. **诚实记录帮助条件、把握度与模考锁定**：
   - **提示与把握度**：L1–L3 渐进提示由学生按需展开，展开后该题即使答对也记为使用提示；提供「不稳/猜测」（快捷键 `G`）标记，标为不稳的答对题不计作稳固独立答对，导出 `confidence=uncertain`。简答留空直接看解析记录 `attempted=false | assistance=solution | grading=none | outcome=not_attempted`，禁止自评为答对。
   - **模考防泄题与锁定**：模考未交卷时隐藏闪卡入口、单题解析、主题筛选与内部剧透 ID（题头仅显示中性纸卷号 `[Q01]`/`[PQ01]`…），浏览器直接打印（`Cmd+P`/`Ctrl+P`）亦强制采用空白卷样式；交卷前诊断面板仅显示已答/未答/标星进度。
   - **中断、暂停与提前接触诚实记录**：未交卷切回练习模式会暂停计时并记 `exam_interrupted=true`；手动暂停计时或运行中刷新记 `timer_paused=true`；交卷前在练习模式打开过诊断报告或翻看过同套记忆闪卡分别记 `topics_exposed=true` / `flashcards_viewed=true`；触发过「打印解析版」对尚未定稿题目独立保留 `assistance=print_preview` 与 `solution_exposed=print_possible`（不覆盖简答自评，不把未重练首答误标 `reproduction=true`）。上述任一情况均不计入「本轮首次独立答对」。之前在练习模式已展开解析的题切回模考后自动锁定、不计本轮（`prior_practice_locked=true`、`counted_in_current_exam=false`）；点击「全部重置并乱序重练」或「重新做题」均会保留已见解析题的首答史、提示与曝光证据（不计为首次独立答对）；确认「清除本机记录」会移除原作答数据并保留 `history_unknown=true`，避免清除后的重答被误判为首次独立答对。
   - 在练习里已勾选多选项或写入简答草稿的题，切换模考后仍能继续作答，交卷时附带 `prior_practice_work=true`。打开页首、题目或闪卡里的章节链接会记录 `notes_opened=true`。只看闪卡提示也计入 `flashcards_viewed=true`。新打开的辅助资料不追溯改变已提交的判断。
   - 退出错题重练时，未重新交答的题恢复进入重练前的作答、草稿和自评，已作答题保留本次结果和首次记录。重练前只看过提示的题保留提示次数。
4. **本地闭环回传、内容版本隔离、软计时与双模式打印**：
   - **诊断报告**：主题分母只含本轮已作答且已提交的题，未答及锁定题单列。提示、自评和重做分开看。按实际答题情况给一个下一步建议，可直接回看待订正的原题与解析，错选项对应的误解只供核对。
   - **版本隔离与核对**：`render_quiz.py` 按标准化测验内容生成 12 位哈希（`data-quiz-version` 并拼入 `data-storage-key`）隔离浏览器 `localStorage` 进度；反馈摘要附带 `quiz_version=<12位哈希>`，`course_delivery.py begin --activity feedback` 强制校验版本一致（缺失/不匹配时可用 `legacy_quiz_version` 或拍照模糊 `unverified_quiz_version: true` 保留为待核对记录）。
   - **统一统计口径与回传动作**：诊断报告、分主题统计与首推主按钮「复制反馈摘要给 AI 规划器」（自动携带题号、`quiz_version` 与帮助条件）统一按当前视图范围（全卷或重练子集）单列 **本轮首次独立答对**、**学生自评正确（待核对）**、**看解析后重练答对**、**用过帮助或待核对**（含部分正确、不稳、待自评等）、**需订正**、**未尝试 / 未交卷** 与 **先前练习已锁定**。学生将摘要贴回聊天完成 `practice/` 批改后，规划器优先给出一个明确后续动作（如先跳回笔记相关推导，再做一道未见过的变式）。
   - **软计时器**：剩余时间随版本键保存，刷新后以暂停态恢复；到时弹窗可交卷或继续作答（导出明确区分 `计时状态：限时内作答`、`到达限时`、`已超时继续作答`、`曾暂停计时`、`模考曾中断`，均含 `限时 MM:00`）。
   - **追问与双模式打印**：每题解析与闪卡背面提供「复制追问给 AI 教师」按钮；顶部提供「打印空白卷」（卷首印 `quiz_version=<版本>`、题头印中性纸卷号 `[Q01]`/`[PQ01]`…，隐藏答案/提示/内部 ID/能力与主题标签及简答草稿，为简答题留带横线手写区，支持从闪卡页直接打印空白测验卷）与「打印解析版」（交卷后或练习模式可用，自动展开原文依据折叠框）。网页本地状态仅保存在浏览器 `localStorage`，不篡改正式课程记录。

## JSON Schema（`schema_version: 1`）

```json
{
  "schema_version": 1,
  "course": "课程名",
  "unit": "单元或试卷范围",
  "scope": "本次覆盖章节与来源范围说明",
  "mode_default": "practice",
  "time_limit_minutes": 25,
  "note_href": "../notes/chapters/C01.html",
  "intro_html": "<p>可选导语，交代练习重点与允许参考条件。</p>",
  "questions": [
    {
      "id": "Q01",
      "type": "single_choice",
      "topic": "指数衰减模型",
      "ability": "辨别参数意义与单位",
      "difficulty": "standard",
      "origin": "past-paper",
      "source": "2024 真题 Q1(a)",
      "note_anchor": "topic-<由 render_notes.py --list-anchors 获取的20位哈希>",
      "prompt_html": "<p>题干（公式必须使用原生 MathML，如 <math><mi>λ</mi></math>）。</p>",
      "options": [
        {
          "id": "A",
          "html": "<p>正确选项</p>",
          "correct": true,
          "rationale_html": "<p>为什么正确。</p>"
        },
        {
          "id": "B",
          "html": "<p>常见误解选项</p>",
          "correct": false,
          "misconception": "混淆衰变常数与半衰期",
          "rationale_html": "<p>为什么错，指出对应的条件或概念混淆。</p>"
        }
      ],
      "hints": [
        { "level": "L1", "title": "先核对定义对象", "html": "<p>注意是尚未衰变的粒子。</p>" }
      ],
      "explanation_html": "<p>完整解析与物理/学科意义。</p>",
      "citation_excerpt_html": "<p>讲义第 3 页原文或真题评分要点摘要。</p>"
    },
    {
      "id": "Q02",
      "type": "short_answer",
      "topic": "边界条件与推导",
      "ability": "写出关键推导与成立前提",
      "difficulty": "exam",
      "origin": "variant",
      "source": "改编自 Lecture 2 例题",
      "note_href": "../notes/chapters/C02.html",
      "note_anchor": "topic-<由 render_notes.py --list-anchors 获取的20位哈希>",
      "prompt_html": "<p>简述该结论成立的必要条件，并写出关键一步关系。</p>",
      "model_answer_html": "<p>写出完整参考结论与关键中间式。</p>",
      "key_points": ["声明适用前提与正方向约定", "写出关键关系式并核对单位"],
      "explanation_html": "<p>说明易丢分采分点与替代写法。</p>"
    }
  ],
  "flashcards": [
    {
      "id": "FC01",
      "topic": "衰变常数",
      "source": "Lecture 1 · Slide 4",
      "note_href": "../notes/chapters/C01.html",
      "note_anchor": "topic-<由 render_notes.py --list-anchors 获取的20位哈希>",
      "front_html": "<p>请用英文陈述衰变常数的精确定义，并给出单位。</p>",
      "hint_html": "<p>关键词：probability per unit time / undecayed particle。</p>",
      "back_html": "<p lang=\"en\">The probability per unit time that an undecayed particle decays; unit <math><msup><mi mathvariant=\"normal\">s</mi><mrow><mo>−</mo><mn>1</mn></mrow></msup></math>.</p>"
    }
  ]
}
```

- `questions[].type` 支持 `single_choice`（2–8 项，恰 1 项 `correct: true`）、`multi_select`（2–8 项，至少 1 项 `correct: true`）和 `short_answer`（必需 `model_answer_html` 与 `explanation_html`，可选 `key_points` 数组与 `placeholder`）。所有题型均要求非空 `explanation_html`。
- `questions[].difficulty` 仅允许 `foundation` / `standard` / `exam`；`questions[].origin` 仅允许 `past-paper` / `teacher-exercise` / `variant` / `self-authored`。
- **防剧透与粗粒度主题**：每套测验的 `topic` 应收敛为 **2–3 个粗粒度课程模块**（避免 1 题 1 个超细主题既剧透考点又让筛选器失效）；渲染页面会自动在作答揭晓前隐藏 `所测能力`（`.q-ability`），在模考进行中及空白打印卷下同时隐藏 `.q-topic` 并禁用主题筛选框。冲刺/复习题干中不要放“【请仔细读清坐标约定！】”这类红灯提示或括号里的隐性采分点剧透（把隐性评分习惯留到 `key_points` 里供交卷自检）。
- 若填写顶层或逐题/逐卡 `note_href` 与 `note_anchor`，可直接读取 `render_notes.py` 输出 JSON 中的 `anchors` 映射表，或跨会话运行 `python3 <study-notes>/scripts/render_notes.py --list-anchors <课程记录根>/notes/chapters/C01.html` 获取精确的哈希锚点 ID（`topic-...` / `eq-...` / `term-...`），无需手工猜锚点或正则解析 HTML；`note_href` 支持单层/多层指向 `notes/` 的相对路径（如 `../../notes/chapters/C01.html`）、带点与中文文件名；不确定具体小节 ID 时省略 `note_anchor` 以直接链接到章首页，`course_delivery.py finish` 会核验每个目标文件及 `#锚点` 是否存在。若某道错题变式针对的是练习批改后新暴露的易错点并锚向章笔记，请先将该易错点增量补写进对应章笔记再回链，避免学生点回笔记扑空。
- 至少包含 `questions` 或 `flashcards` 其一。所有 HTML 片段禁止裸 LaTeX（`$...$`、`\\frac` 等；代码内的普通转义如 `\n`、`C:\Users\...`、`$PATH` 不受误伤）、禁止 `<script>`、禁止外部图片 URL，选择题选项 `html` 禁止嵌套 `<a>` 链接；本地图片经 `passive_images.py` 校验内嵌为 PNG/JPEG/WebP data URL。

## 渲染与正式交付命令

先在课程目录外预览检查（`--input -` 支持从 stdin 读入草稿 JSON），再以 `questions` 角色正式发布到 `quizzes/`，并纳入 `course_delivery.py` 核验：

```text
python3 <practice-builder>/scripts/render_quiz.py --input <草稿.json> --output <课程外预览目录>/quiz-preview.html
python3 <study-planner>/scripts/course_records.py read --root <课程记录根> --path quizzes/<ID>.html
python3 <practice-builder>/scripts/render_quiz.py --input <草稿.json> --root <课程记录根> --path quizzes/<ID>.html --expected <上一步sha256或absent>
```

在 `course_delivery.py begin` 中可使用 `--activity quiz`，`expected` 中填写 `{"path":"quizzes/<ID>.html","kind":"quiz","freshness":"new"}`；`finish` 会核验并更新 `index.html` 的“备考交互测验与闪卡”栏目。

“重新做题”保留提示和已看解析等证据。确认“清除本机记录”后移除原作答数据，保留接触史未知的状态。导出标记 history_unknown=true 时，不计为首次独立答对。清除只针对当前测验，课程重学另走轮次切换。
