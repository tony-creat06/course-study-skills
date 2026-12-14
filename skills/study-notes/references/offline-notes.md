# 离线网页与按需PDF

内部准备UTF-8 JSON，不作为学生输入要求。新生成使用schema_version为3；旧v1/v2继续按原结构渲染，不批量迁移。必需字段为course、unit、kind（lesson/chapter/course）、scope、sources、items、coverage；可选intro_html串联本章问题与主题，lesson_links索引已有课笔记。章是主要阅读单元，lesson按需要使用，course只在规划确认整门课程完成后生成。

sources数组含module、path、sha256，引用实际存在的反馈快照。items每项是一节连贯正文，含id、title、source（原页/小节或题号定位）、source_refs（sources里课程相对路径）、body_html、summary_html。v3不再要求把每节分类为concept/term/derivation/exam；章节按知识联系展开，可在同一节结合概念、推导和例子。

标为 included 或 merged 的每份来源，都应出现在所映射正文节的 source_refs 中。合并短课后核对当前课节和章节两个文件的版本。任一文件缺失或内容改变，待补清单会重新列出该课节。重排或删除章节前检查 current.md 的续学链接，保留对应锚点或同步修正链接。

## 正文与辅助视图

body_html直接组成默认可连续阅读的完整正文，不能把核心定义、理由或证明藏在details里。summary_html用于单独的精简视图，应保留关键路线和条件，不以摘要替代正文。以下字段按需使用：

- supplement_html、supplement_title：可折叠的补充内容和标题；不放正文不可缺的推理。
- recall：回忆问题字符串数组；hints：title/html对象数组，按起点线索、关键选择递进；answer_html：按需揭示的参考答案。hints和answer_html需有recall；未配回忆任务的正文节无需凑题。supplement_title需有supplement_html。
- related：同页其他item.id数组；aliases：便于中英文检索的别名数组。稳定锚点从item.id生成，重排不改变定位；同页先修解释必需时纳入正文，而非仅指向外部文件。
- exam_basis（requirement/past-paper/reference）与exam_reference成对出现；前两类必须采用exam-analysis反馈，reference用于清楚标注的自拟参考表达。必要英文定义与state / define / explain放在概念附近，避免重复独立单元。

每个输出主题都有稳定ID。course.md里的学习者事实、practice里的提示与结果不复制成笔记掌握状态。v1/v2旧数据的detail_html、definition和key_steps等字段仍沿用旧格式，不混入v3。

## 可选术语与关键公式

v3可选根字段terms、equations与quiz；旧v3数据不需补字段，v1/v2仍用原结构。内部JSON由模块从正文和原反馈提取，不要求学生维护索引。先写清正文，再选有查阅价值的术语/符号与反复引用的关键关系，不逐行编号。

quiz为可选概念检查题数组（省略时保持完整正文、精简复习、回忆三视图不变）：每项需包含id、section_id、source_refs（与所属section共用来源）、prompt_html、options（2–6项，含id/html/correct/rationale_html，恰1项correct=true；选项`html`内不可放`<note-ref>`或`<a>`链接，以免点链接误交题）、explanation_html及可选hints（1–3条）；用于快速检验概念理解并一键跳回对应正文小节。答题后再显示所属小节，避免标题提前给出判断。计数限当前打开的页面和当前显示的题目，区分本页未用提示、提示后和重做答对。重新打开页面无法证明首次独立完成。

terms每项必需id、term_zh、term_en、meaning_html、section_id、source_refs；section_id为解释所在的item.id，source_refs引用实际采用的反馈。可选symbol_html、units_html、conditions_html、aliases。meaning_html是与正文一致的短解释，首次正式定义仍在正文；符号的单位/条件按本模型填写，不能机械补齐或跨上下文合并。

equations每项必需id、title、section_id、source_refs、math_html，可选conditions_html；math_html恰含一个display="block"的MathML公式。把`<note-equation ref="公式ID"/>`放在该section_id的body_html中，恰放一次，作为公式的正文位置；编号由渲染器生成，不在正文手写易失效的编号。需要多个相邻关系时可用一个合法MathML结构表达，但不把整段证明塞成一个编号。

`<note-ref kind="equation" ref="公式ID"/>`或`<note-ref kind="term" ref="术语ID"/>`生成可定位的同页引用；ID必须存在且稳定。标记仅是内部片段语法，成品替换为正常HTML/MathML，不加载外部脚本。正文内点击公式或术语链接会先弹出右下角速览浮层展示公式/条件或术语含义（Esc关闭，亦可一键跳转到原文位置）；当章节包含多节及术语/公式或`related`关联时，精简复习视图会自动派生可折叠的「本章知识脉络图」并支持直接跳转回正文小节。引用处写清选用理由；速查表和编号帮助回到解释，不替代核心定义、推导和条件。最终核验所有目标、来源、条件与实际桌面跳转。

## 反馈覆盖映射

生成前从原反馈列重要主题，随后每项coverage包含id、topic、source_refs、status、item_ids，可选source_location和reason。status为included、merged、omitted或unresolved：前两者必须指向实际item.id并共享反馈来源；merged、omitted、unresolved必须说明reason；后两者的item_ids为空。每个输出主题必须有输入主题映射。

覆盖表描述内容与来源，不含mastery或日程字段。没有采用的背景元数据不强制列作知识点。重要遗漏/待核对项在网页“本次未展开的内容”中说明；完整映射保留在网页元数据和内部数据中，供规划接收。结构合法不证明原反馈完整或推导正确，必须逐项回读原反馈核验。

## HTML与自足资源

课堂 Markdown 可含标准数学定界符。若本地有支持 sandbox 的 Pandoc，可运行 `python3 <study-notes>/scripts/lesson_math.py <课堂.md>`，只把提取的公式经标准输入转成 MathML 片段。按返回的行号、字符区间与原式核对，再将 `mathml` 放入对应 v3 正文位置。除去 TeX 注释后仍须经过现有片段与整页校验。缺少转换器、命令不支持或结果有疑点时逐式用原生 MathML 编排并核对，无法确认就保留该项待补。课堂原文不因笔记失败而改写。

片段采用良构HTML、figure/figcaption及原生MathML Core：闭合标签、<br/>、&amp;。公式例如`<math><mfrac><mn>1</mn><mi>λ</mi></mfrac></math>`。分数、积分上下限、上下标、同位素/张量前后标和指数采用对应的MathML Core结构（如mfrac、msubsup、msub、msup、mmultiscripts/mprescripts/none，避免使用Chromium已移除的mfenced/menclose，括号用`<mrow><mo>(</mo>...<mo>)</mo></mrow>`）；mtext用于文字标签，不把整行公式或文本速记包进mtext冒充已排版公式。不可把数学LaTeX放code/pre绕过排版（代码内的普通转义如`\n`、Windows路径`C:\Users\...`与全大写环境变量`$PATH`不受误伤）；复杂公式逐式比对与实际查看。脚本拒绝脚本片段、外部加载及裸TeX。正文清楚解释公式和图像，不能只交付符号序列。

若在准备草稿时借助 Pandoc 等转换工具将 Markdown/TeX 转为 MathML，提交 `render_notes.py` 前只剥离严格净化器拒绝的非语义外包标签与属性（如 `<semantics>`、`<annotation>`/`<annotation-xml>`、`<mstyle>`、`<colgroup>` 及内联 `style` 属性），完整保留内部的语义 MathML 结构（`<mfrac>`、`<msup>`、`<msub>`、`<msubsup>`、`<msqrt>`、`<mtable>` 等），随后仍须经 `render_notes.py` 预览并在桌面浏览器核验渲染效果。

已核验图像可在内部JSON的img src中保存为PNG/JPEG/WebP的base64 data URL，使JSON移到另一目录后仍可独立重建；正式长期保存优先采用这种自足形式，不能依赖会清理的临时图片路径。每图解码后不超过20 MB，base64须合法且规范，声明MIME须与图片字节签名一致；渲染与发布核验使用同一私有安全助手，拒绝SVG、其他data类型及外部图像URL。旧的JSON相对图路径仍支持：渲染时限制在输入目录内，核对格式/大小并内嵌；这种旧数据仍依赖原图文件，移动时须一并保留并再次渲染核验。格式/签名校验不替代教学图像的内容与显示核验。样式与脚本随Skill安装，生成时完整嵌入HTML；成品不用携带这些资产文件或联网。检索当前整份笔记的中英文正文、名称与别名，不加载外部索引；检索切回完整视图定位正文；回忆任务本身不提前显示答案片段。禁用脚本仍应直接读完整核心正文。

可选lesson_links为title/path数组，path相对notes/，例如lessons/L01.html；用于章节索引。每份HTML独立包含正文，索引链接不是阅读依赖。

课程外预览只新建.html文件；已有文件、链接及其他后缀会被拒绝。重试请换新预览文件名（`--input -` 支持从stdin读入草稿 JSON；跨会话查询已有笔记的精确 HTML 锚点可运行 `--list-anchors <notes/chapters/C01.html或.json>`）；正式更新使用下方带旧SHA的保存模式：

```text
python3 <study-notes>/scripts/render_notes.py --input <内部草稿.json> --output <项目测试目录>/preview.html
python3 <study-notes>/scripts/render_notes.py --list-anchors <课程根目录>/notes/chapters/<章ID>.html
```

正式保存时，同一稳定章ID对应JSON与HTML。先在课程外预览并核验内部草稿，再取得实际采用反馈及两份目标的旧SHA。将自足JSON用notes角色带旧SHA保存、回读核对，然后从已保存JSON发布HTML：

```text
python3 <study-planner>/scripts/course_records.py read-set --root <课程根目录> --paths lessons/<课ID>.md notes/chapters/<章ID>.json notes/chapters/<章ID>.html
python3 <study-planner>/scripts/course_records.py write --root <课程根目录> --role notes --path notes/chapters/<章ID>.json --expected <JSON旧SHA或absent> --body-file <已核验内部草稿.json>
python3 <study-planner>/scripts/course_records.py read --root <课程根目录> --path notes/chapters/<章ID>.json
python3 <study-notes>/scripts/render_notes.py --input <课程根目录>/notes/chapters/<章ID>.json --root <课程根目录> --path notes/chapters/<章ID>.html --expected <HTML旧SHA或absent>
```

sources只列实际存在且采用的反馈；read-set按实际来源扩充，不局限示例中的一课。正式JSON内嵌需要的图片，不能只在临时目录留下草稿或图像。HTML保存持共享锁，同时核对本次读取的输入JSON字节版本、反馈/目标SHA与覆盖映射，再备份、原子替换并回读；输入在渲染后变化时拒绝发布旧正文，重新读取已保存JSON后重建。JSON也独立接受旧目标SHA保护。手改/来源冲突先合并，不改成absent强写。

JSON与HTML是分别保存，不是成对原子提交。JSON已存但HTML发布失败时保留旧HTML，由规划在既有检查点记录具体待重建范围；重新读取变化来源/目标后合并重建，不回滚课堂事实，也不把尚未成功的HTML称为已更新。两份均成功回读后交付路径与版本。notes不能bundle或recover；原main/analyst未完成批次由其维护者处理。

## 实际验收与PDF

电脑为主要排版和验收目标：断网打开单文件HTML，检查连续正文、合理行宽、目录、公式图像、三个视图、补充折叠、回忆提示/答案、同页链接、检索空结果、缩放和键盘操作。长公式局部滚动，不能挤坏桌面正文。手机为可选辅助，不要求每次做手机适配或将其设为交付门槛，也不为迁就手机删减内容、增加折叠。源码/结构检查不替代显示验收。

用户需要PDF时，用可用浏览器导出或打印保存到同一课程notes/exports/，保留课/章/课程ID和来源HTML版本。打印前恢复完整正文与全部主题、退出回忆遮答、展开补充；不能让搜索筛选省略其他内容。打印后恢复原视图、筛选和展开状态。原反馈未纳入/待核对说明仍保留。

JSON/HTML共享助手不写二进制PDF。PDF为独立阅读快照，更新网页不自动覆盖已批注文件；新导出保留旧批注。无导出工具时说明限制，不将HTML改后缀冒充PDF。实际查看分页、完整正文、中英文、公式、图表和适合iPad批注的阅读空间。未测试iPad硬件时不称硬件已验收。

## 符号与离线参数图

术语条目支持可选纯文本 `quantity_type`（标量、矢量、算符等）和 `context`（模型与符号作用域）。同一符号含义改变时使用不同稳定 ID、正文定位与来源，复用相同 `symbol_html` 会在速查中列出另一含义。首现仍需在正文解释。

v3 章节的每个 item 可放一个 `parameter_plot`。例为归一化衰减模型的教学采样，正式使用按原模型充分采样。横坐标严格递增（2–1000 个），2–24 档有不同标签，每档 y 与 x 等长、有限、共同定标。图放在该节正文之后，按比较任务拆节。横纵轴标单位。只接收连续区间的数据，无外部脚本或表达式求值。

```json
{
  "caption": "相同初始比例下，衰变常数越大，剩余比例下降越快。",
  "x_label": "时间 t（s）", "y_label": "剩余比例", "parameter": "衰变常数 λ",
  "x": [0, 0.5, 1, 1.5, 2],
  "series": [
    {"label":"0.5 s⁻¹", "y":[1, 0.7788, 0.6065, 0.4724, 0.3679]},
    {"label":"1 s⁻¹", "y":[1, 0.6065, 0.3679, 0.2231, 0.1353]}
  ]
}
```

在正文保留主要比较、依据和必要数字。禁用脚本时显示首档；打印保留当前档。回忆追问只带题面，隐藏的答案和提示不得进入复制内容。用含分式和上下标的实际样例核对追问和单公式复制结果。

探索式参数图可同时增加纯文本 `prediction` 与 `explanation`。前者是固定条件下的一个可跳过预测，后者给出观察位置、变化和原因。此时 caption 改用中性名称，如“不同衰变常数下的剩余比例”。打印展开解释。学生拖动滑块或查看答案不等于已经会推理。

## 有方向的轨迹图

v3 的 items 中可放一个 `trajectory_plot`。字段为 caption、x_label、y_label、points、explanation，另可加 prediction。points 是按时间先后排列的 3 到 2000 个有限数值点，每点为 [x,y]。可折返或闭合，不按横坐标排序。渲染器以原点为中心，两轴等比例，标注起终点、方向箭头和端点数值。用于相平面时注明坐标单位或无量纲化依据。图中解说写明读图步骤、至少一次具体验算及其适用条件，不泄露独立练习的答案。仅使用来源中已解释的轨道，按方程核验初值、流向和端点。精简与回忆正面不显示正文图。

例如课堂已讲平面匀速圆周运动，令 t 从 0 走到 π，每隔 π/80 取样，用 [cos(t), sin(t)] 生成上半圆。应从 (1,0) 逆时针到 (−1,0)，途中经过 (0,1)。用精确端点替换浮点余差，核对方向和位置。多个状态需要比较时分别说明尺度，不能直接比较不同缩放下的图上距离。
