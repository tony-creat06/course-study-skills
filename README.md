# Course Study Skills

Five coordinated [Agent Skills](https://agentskills.io/specification) for learning a course from your own materials. Start a lesson, get a hint, practise on a new problem, and return later to see what you can do independently.

**v0.10.0 · Teaching and review**. A lesson can span several connected ideas or several replies. For a first encounter, the [beginner guide](skills/course-study/references/first-contact.md) uses concrete checks before relying on an unfamiliar distinction. The [standard guide](skills/course-study/references/standard.md) keeps the reasoning behind key steps. The [quick review guide](skills/course-study/references/quick-review.md) brings back method choices and common traps, even outside exam season. Only the current guide is needed. Say “快速复习一下上一节，直接讲完” for a one-off review without restarting or changing your usual pace. Switching out of quick review without specifying a new pace restores the normal pacing decision. An explicit pace still takes priority.

**v0.9.1** keeps pre-restudy feedback out of current recommendations, checks pending reviews before publication and adds time-ordered trajectory plots. A [single-task shortcut](skills/study-planner/references/course-files.md#单题快速交付) saves a new practice pair or feedback with the same version checks as the full workflow.

The suite uses [shared student output rules](skills/study-planner/references/student-output.md) for all five skills. Use native display math for key equations in supported chat and dollar-delimited math in teaching Markdown. Checkpoints and navigation use plain text. Offline readers validate native MathML, keep formulas intact in tutor prompts and isolate recall questions from hidden answers. Chapter notes support [symbol context and optional interactive parameter plots](skills/study-notes/references/offline-notes.md).

The planner prioritizes the active round of study and tracks saved lessons awaiting chapter notes in `status.deferred_notes`. A matching classroom snapshot and included or merged topic coverage in a verified chapter clear each reminder. Existing courses keep their history. Teaching and feedback now distinguish method choice, assumptions, transfer and delayed retention.

The bundle is for sustained, systematic course teaching from a usable set of lecture notes, slides, classroom transcripts, handwritten notes, prescribed texts, teacher exercises, past papers, marking schemes, and revision materials. Uploading a complete term in advance is not required. Lab procedures, apparatus operation, risk assessments, experimental data, lab reports and isolated questions do not implicitly start the suite. Explicit component invocation remains available. It keeps one course plan and separates teaching, evidence-based exam analysis, and question design so that these responsibilities do not conflict.

## Measuring learning

Ask “我现在能独立做哪一步，下一步最值得练什么？” or run the following from the bundle root with `ACTIVE_ROOT` set to the active course record directory.

```sh
python3 -B skills/study-planner/scripts/course_delivery.py evidence --root "$ACTIVE_ROOT" --student
```

Add `--goal "摩擦功"` for a specific recorded goal. The Chinese summary shows up to three recent skills and one suggested next exercise. Omit both options for the full JSON trail. Chapter restudy stays separate from the main course.

The [teaching and evidence guide](skills/study-planner/references/learning.md) connects lesson decisions to observed work. Use `course_delivery.py evidence --root <active-root>` to inspect verified feedback by goal and dimension. Baseline and comparable new tasks, supported practice, transfer and delayed probes stay separate. Missing evidence is unknown. No scores are inferred from attendance or page interactions. Feedback annotations must match visible work for the individual question. Delayed retention needs a prior independent success for that skill. The quiz report separates unanswered questions and suggests a next step. In chapter notes, hints and retries remain visible in the current session's results.

For task creation, use the current root and pass the latest `round_token` in the begin request JSON. Chapter returns update review items while preserving the main checkpoint. Archive removal preserves unknown and edited files. See [study rounds](skills/study-planner/references/study-rounds.md).

## Included skills

| Skill | Use it for |
| --- | --- |
| `study-planner` | Main entry point: continue a course, select the next lesson or practice, and maintain a flexible, exam-aware plan with saved evidence. |
| `course-study` | Coherent university-style lessons, local prerequisite repair, and temporary concept or question help. |
| `exam-analysis` | Traceable analysis of course requirements, past papers, marking schemes, question types, and topic statistics. |
| `practice-builder` | Teacher- and past-paper-grounded exercises, variants, complete solutions, and checking notes. |
| `study-notes` | Bilingual concepts, terms, exam expressions and derivations from the other modules' saved feedback; complete offline chapter notes, course-end synthesis and optional PDF export. |

`study-planner` is the normal entry point. The other four skills can also be invoked directly for a focused task.

## Compatibility and installation

Choose an agent that reads `SKILL.md`, can open references and scripts in sibling skill folders, and can run local Python 3.11+ with access to your chosen course directory. The helpers use the Python standard library. A chat-only client can follow the teaching instructions but cannot verify saved progress or build the offline pages without file and command access.

- **Skill discovery** depends on the host. Use its skill directory and invocation syntax. For example, [Google Antigravity](https://antigravity.google/docs/skills/) documents a workspace directory at `.agents/skills/`. Hosts may also support a global directory. The optional `agents/openai.yaml` files provide UI metadata for hosts that read them.
- **Course files** belong in a visible directory outside the skill installation. Grant read access to the selected sources and write access to the output directory. Move originals only for a requested managed archive.
- **Operating systems**. Use macOS or Linux for the full workflow. Native Windows record locking is experimental. The complete material and publishing workflows still need Windows validation.

Get a [release archive and matching SHA256 checksum](https://github.com/tony-creat06/course-study-skills/releases) or use this checkout. Install all five directories under `skills/` side by side at the same version. Each installed directory should directly contain its own `SKILL.md`. Copying a single skill breaks relative links to shared tools.

For a fresh installation on macOS or Linux, set `SKILLS_DIR` to your host's actual skills directory. Run this from the extracted bundle or repository root.

```sh
python3 --version
(
  set -eu
  : "${SKILLS_DIR:?Set SKILLS_DIR to the directory your agent reads}"
  mkdir -p "$SKILLS_DIR"
  for name in study-planner course-study exam-analysis practice-builder study-notes; do
    src="skills/$name"
    test -f "$src/SKILL.md"
    target="$SKILLS_DIR/$name"
    if [ -e "$target" ] || [ -L "$target" ]; then
      echo "Existing installation at $target. Follow the upgrade instructions." >&2
      exit 1
    fi
  done
  for name in study-planner course-study exam-analysis practice-builder study-notes; do
    src="skills/$name"
    cp -R "$src" "$SKILLS_DIR/$name"
  done
  python3 -B "$SKILLS_DIR/study-planner/scripts/course_delivery.py" --help
)
```

For upgrades, finish or recover pending course record and material transactions first. Back up the existing five directories and check for local edits. Update them together at their original location, avoiding duplicate installations. Reload skills in your agent and check that it can find `study-planner`. Existing courses stay in place. Regenerate saved HTML pages from their original drafts to pick up new page behavior.

## Start studying

Use plain requests such as the examples below. If your agent needs an explicit selection, choose `study-planner` first.

An explicit [fresh start](skills/study-planner/references/study-rounds.md) creates a separate study round. Original sources can be shared. Lesson history, pending work, quiz feedback and saved browser answers stay separate. The course portal and `status --root` follow the active round. Always use the returned root for subsequent commands. Restarting preserves older files and does not erase platform memory.

```text
忽略以往进度，沿用本套讲义，从第一课重新学，用标准大学步幅。
只重学第三章，保留其他章节的进度。
回到主线，继续学习。
```

For an existing course with saved records:

```text
继续学习课程 X，读取已有课程记录并安排下一段。
```

For a quick start from a single handout or read-only folder kept in place (no full archive move required first), name the material path and a visible course output directory:

```text
按这份讲义（<单份讲义或只读目录路径>）从头学，原文件保留在原处，学习产出放到 <可见课程目录>，先讲第一段。
```

For a full new course with a batch of raw materials to organize into a managed course folder, state its identity, the raw material paths, and a visible course directory:

```text
我想从零系统学习课程 X。请将 <原资料路径> 中的全部课程资料移入 <可见课程目录>，完成分类和章节索引，再开始教学。
```

The skills treat learner-provided materials as the primary source. Recent two to three years of past papers are the highest-priority evidence for exam style; teacher exercises establish course emphasis; older papers are secondary. AI-authored variants and new questions supplement the limited supply of original questions, and are explicitly labelled as such.

## What is included and excluded

The repository contains five reusable skills, Python helpers, offline HTML assets and synthetic tests. Personal course materials, progress and learner responses stay outside the bundle.

Use a new `.html` file for a note or review preview and a new `.json` file for draft statistics. Shared updates check the expected file version. When publishing notes, the renderer checks the saved draft and source versions under the course lock.

Exam records, profiles and statistics form a recoverable `analyst` bundle. The planner reads one consistent snapshot with `read-set` and shares it with teaching and question design. An interrupted bundle blocks shared reads until recovery. Analysts can recover their own exam bundle. Only the planner’s `main` role can change the shared plan or checkpoint. The writer also supports recovery of older v1 main journals.

The planner compares source-backed question styles, ability chains and observed mark allocations with existing teaching and practice, then records specific supplements and their actual coverage. History, partial-paper marks and personal priorities remain distinct. Summary fields preserve joint allocations and source parts; missing style labels stay unclassified. When the exam is near and time is insufficient, the planner changes the same plan, prioritizes the necessary teaching and practice, and records deferred depth for later completion. Analysis supplies evidence rather than maintaining a competing schedule.

Numeric unclosed-formula and common raw-LaTeX checks, author solutions versus student delivery, and recoverable learning-record saves remain included. Shared writes and `read-set` use POSIX locks on macOS and Linux. The experimental Windows backend uses a byte-range lock on the same coordination file. A bundle updates files in sequence with explicit finish/abort recovery. The lock coordinates helper users; separate single-file writes and external editors do not automatically become a consistent exam publication. Content and source checks remain necessary. Complete any pending bundle before rolling back to an older writer, which cannot recover v2 journals. Existing course formats remain readable without migration.

The personal teaching-experience loop remains lightweight: reuse relevant strategies, record concrete feedback and problems, apply a small adjustment, and retain, revise or retire it from later observations. Each learner's strategies stay in their own records. Without new evidence, strategies can remain unchanged; each run is not guaranteed to improve learning.

Personalization uses local course records, not automatic rewriting of the shared skill source. Preferences can change or be withdrawn. Cross-course reuse requires the same learner and explicitly general preferences from designated records; personal records are not published with this bundle.

Helper regressions and bounded simulated use check software and workflow behavior. They do not establish superior learning, long-term retention, or exam results compared with direct-file tutoring. Important course-specific content still needs checking against the teaching materials.

## Materials and course files

Choose a visible `course-home`. Managed materials go in `<course-home>/资料/` and course records and student outputs default to `<course-home>/学习产出/`. Keep them outside hidden agent directories, temporary worktrees and folders containing `SKILL.md`. Check the actual sources, paths and permission before any separate migration of an existing course.

Two starting modes are supported so you do not have to reorganize a whole folder before trying one handout:

- **Single-handout / read-only quick-start**: when you point to one or a few handouts to start immediately, or ask to leave original files in place, `study-planner` confirms a visible writable output directory and initializes read-only source access (`course_files.py init --materials-access read_only`, optionally registering in-place references with `course_files.py register` or citing `source_paths` per task). Teaching, practice, and notes start right away from a grounded section without forcing a full `setup/intake/import` archive first; you can migrate into a managed archive later whenever you choose.
- **Archivable course batch**: when you supply a batch of materials to organize into `<course-home>/资料/`, initial activation organizes **all files in the supplied batch before teaching, exam analysis or question design**. This means moving the specified raw materials into the visible course folder, classifying them, registering chapter/page/timestamp mappings, creating the fixed `资料/inbox/`, and checking the actual result. It does not mean waiting for a complete term or reading every source page in advance. Files that cannot yet be classified are moved to `unclassified/` with an explicit pending reason. Physical folders separate syllabus, lectures, transcripts, exercises, solutions, exams, revision, textbooks and supplements; chapter indexes link to the same originals rather than copying them per chapter.

Authorized intake moves originals instead of retaining duplicate external copies. A successfully checked move leaves one canonical file; recategorization relocates the same file, and genuinely different revisions remain distinct. The move operation retains a recoverable journal until byte, registry and source-removal checks succeed. Retaining a read-only source is an explicit exception, not a silent copy fallback or a claim that the source was moved. `study-planner/scripts/course_files.py` supplies the underlying guarded material operations (including `import-batch --items-json -` for single-command multi-file intake); exact commands are in `skills/study-planner/references/course-files.md`.

Later materials go in the visible fixed inbox or arrive as an explicitly supplied batch. Normal “continue studying” does **not** rescan or hash every course material. When material work is needed, the foreground workflow lightly inspects the fixed inbox or takes the known batch and checks only those files and their affected dependencies. A full inventory is reserved for the initial supplied batch or an explicit audit. No background watcher is installed. Source changes prompt review of related evidence without erasing historical teaching or learner attempts.

`study-planner/scripts/course_delivery.py` supplies an actual `begin` / `finish` lifecycle for formal course tasks. The planner declares this run's necessary material and output obligations before acting, then finishes against actual saved files, hashes and links. Missing work is repaired and checked again; failure is reported as incomplete. The check is targeted to the current run, not a repeated whole-course audit. It verifies file delivery, not mathematical correctness or learning quality. A prompt or checker cannot force its own invocation: ordinary chat compliance still depends on taking this executable route, and workflow evaluation must inspect the real tool trace and resulting files.

Raw ASR transcripts retain their words and timestamps. Teaching may interpret likely recognition errors using context and corresponding notes; ambiguous terminology, numbers, negations or equations retain the original wording and location in a separate interpretation record.

`index.html` and `index.md` are the visible course entry points. Notes stay in `notes/`, interactive exam-prep quizzes and flashcards in `quizzes/`, new question prompts in `questions/prompts/`, author solutions in `questions/solutions/`, actual attempts in `practice/`, and completed/shown-solution reviews in `reviews/`. Exam/question analysis also publishes a concise learner report at `exam/brief.md`, covering actual source scope, topics, styles, abilities and gaps. Detailed annotations, profiles and statistics stay in the course workspace; the navigation links only the brief. The analyst publishes it with the associated evidence as one recoverable batch. Uncreated outputs are labelled as such. The default index excludes unreleased author solutions and old combined records with unknown answer exposure. Existing course paths and historical work remain intact; later adoption checks their source/history before any separately authorized migration, without replaying lessons or inventing learner answers. Delivery replies include the actual moved count, pending items, absolute inbox link and the applicable note, question-prompt and analysis-brief links. Required but missing deliverables are explicitly incomplete.

## Chapter and course notes

Ordinary lessons have one source of truth, the lesson taught in chat. The [lesson archive](skills/study-planner/references/course-files.md#课堂记录与章末笔记) accepts one selected final reply and checks it against the saved part. A lesson alone defaults to deferred chapter notes. Declared notes remain mandatory, as do notes for requests with `allow_deferred_notes: false`. At chapter end or on request, `study-notes` compiles the actual lessons. The optional [local converter](skills/study-notes/scripts/lesson_math.py) uses Pandoc for checked native formulas in v3 drafts. Manual MathML remains supported. The planner confirms when a chapter's taught scope is complete; partial chapters state their actual scope. After the course is completed, a course note reorganizes the chapters using the learning process and their connections. Students do not fill in another input form, and all four providers need not run again.

### Host-specific settings

Keep teaching and subject guidance in `skills/`. Put reproducible host-specific adjustments, such as paragraph breaks or local paths, in the relevant project’s `AGENTS.md`, `CLAUDE.md` or equivalent host rules. Retest before keeping an override.

The portable archive input is `--reply-file` (or `-` for stdin). An optional Codex adapter accepts `--codex-jsonl <authorized-export> --session-id <id> --turn-id <id>` for one completed turn. It requires matching session metadata, a turn start, a unique final reply and a matching completion. Never search session directories or assume that a host makes a transcript available.

The note module writes only `notes/`, with its own `notes` role; the original roles retain ownership of plans, checkpoints, teaching, exams, questions and learner evidence. The renderer checks feedback and destination versions under the shared lock, preserves backups and refuses stale feedback/manual-edit overwrites. It does not publish hidden future solutions or infer mastery from reading.

New internal drafts use schema version 3: connected lecture sections with the complete core body visible by default, plus separate concise and optional recall views. Concepts, bilingual terminology, examples, English reference expressions and derivation steps belong in the narrative where they explain the subject. Only supplementary material is folded. Source-topic coverage maps locate input topics in the output; a valid map alone does not prove completeness or mathematical correctness. Versions 1 and 2 remain readable without migrating old records.

Each HTML file is self-contained: native MathML, embedded images, inline styles and local search. Desktop reading is primary, with a readable text measure, a persistent chapter index and local scrolling for wide equations. Optional bilingual term/symbol indexes and numbered key equations link back to the full explanations. Concise views retain the starting relationships, method choices, conditions and uses rather than extracting only final results. Basic narrow-screen support is auxiliary. Print/Save PDF includes the full body and supplements, then restores the reading state; annotated PDF snapshots are not overwritten. File/version tests do not establish content accuracy or learning gains.

## Development checks

Use the [progress and teaching replays](tests/learner_replay.md) to check how the model handles chapter restarts, hints and questions about progress in a temporary course.

Run `python3 -B -m unittest discover -s tests -v` for helper regressions (install Node.js in the verification environment as well so the embedded quiz/frontend behavior tests in `tests/test_quiz_behavior.py`, `tests/test_frontend_behavior.py` and `tests/test_student_output.py` run instead of skipping). Mathematical note checks are read-only:

```bash
python3 skills/course-study/scripts/check_math.py --chat-math lesson.md
python3 skills/course-study/scripts/check_math.py --student current.md chapter.html
```

The opt-in chat check accepts balanced formulas in prose and checks the surrounding text and code. The default student check blocks common formula source and malformed MathML. Use `--syntax-only` to inspect legacy Markdown with delimited math. The checker cannot verify every possible command, visual layout or mathematical meaning. Inspect the rendered output as well. Test data in this repository is synthetic and contains no learner records or course PDFs. Record tests include real subprocess interruptions of main and analyst bundles, recovery, stale writes, manual edits, role boundaries and a reader waiting for a complete exam batch. Local release checks run on macOS; `.github/workflows/ci.yml` adds automated Ubuntu Linux and macOS checks (Python 3.11/3.12 + Node.js) and `.github/workflows/release.yml` builds and verifies the tagged release ZIP and SHA256 bundle. A separate Windows job exercises locking and shared record operations. A full Windows course run remains unverified.

## Design references

The workflow adapts specific ideas from Google's [NotebookLM](https://notebooklm.google/) (source-grounded interactive quizzes with per-option error explanations, active-recall flashcard decks, and citation-linked study guides), [Revision Tutor](https://github.com/yangcodingmaster/Revision-Tutor/blob/main/SKILL.en.md) (local reasoning gaps), [OpenTutor](https://github.com/LEARNableLabs/opentutor/blob/main/docs/methodology.md) (concrete revisit and variation tasks), [DeepTutor](https://arxiv.org/html/2604.26962v3) (source grounding, separate tutoring/practice evaluation, and inspectable resume rationale), [Universal Diagnostic Tutor](https://github.com/SenmuuuuW/universal-diagnostic-tutor-skill) (natural-language intent routing and portable end-of-session status cards), and [socratic-tutor](https://github.com/janestreet/agent_skills) (explicit progressive hint escalation ladders during practice and repair). These inform the design; their reported evaluations do not validate this bundle. Coherent lectures, optional in-class checks, and most practice after class remain the defaults.

The [IES study guide](https://ies.ed.gov/ncee/wwc/practiceguide/1) informs the combination of worked examples and problem solving. [Carnegie Mellon's learning principles](https://www.cmu.edu/teaching/principles/learning.html) inform targeted feedback and practice that integrates skills and requires choosing when to apply them. These are design grounds, not evidence that this bundle improves an individual student's outcomes.

The [learning-styles evidence review](https://journals.sagepub.com/doi/10.1111/j.1539-6053.2009.01038.x) informs the distinction between expressed presentation preferences and evidence that a matching teaching method improves learning. Preference updates do not assign fixed learner types or establish effectiveness by themselves.

[ACE](https://github.com/ace-agent/ace) informs incremental experience accumulation, [Reflexion](https://github.com/noahshinn/reflexion) informs concrete failure feedback for a later attempt, and [GEPA](https://github.com/gepa-ai/gepa) informs checking proposed changes and retaining earlier strengths. These ideas are adapted into local learner records; their frameworks are not dependencies and their evaluations do not establish teaching gains here.

## License

MIT. See [LICENSE](LICENSE).
