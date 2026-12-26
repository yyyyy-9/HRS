# HTML Report Studio 模块说明

分屏由 preview_editor 识别编辑目标并同步选区。preview_flow 处理段落、标题与列表的键盘操作。preview_objects 管理单个对象的输入、校验、确认与取消。所有修改回到同一份 Markdown 和文稿历史，公式原位编辑与完整窗口共用 formula_editor。

预览提交由preview_commit统一保留节点、清理失效间隔；不能把移入的相邻节点再当成待清理游标。文稿撤销沿原快照与时间元数据，源码编辑从 CodeMirror 事务记录改动区间和前后选区。其它整稿修改由 SourceMap 定位。source_projection 独立标记并按需滚动源码，分屏在最新预览提交后标出对应块。离线Reader消费导出时原notebook索引的DOM归属元数据，筛选专题和目录层级；object_catalog同时持有共享的章节/对象编号函数。筛选只改变显示，不增加解析器或改动源归档，公式号码复用原已生成字形，无需携带数学运行库。
公式编辑由 formula_editor.js 惰性加载离线 MathLive，等待数学字体就绪后显示。配对上下标移动与结构间隙定位使用 MathLive 的公开接口。固定版本的 MathLive 复用每轮排版的原子节点索引，选区变化才重绘，范围合并保留单个原子的几何边界。源码包中的 tools/patch_mathlive_selection.py 可从标明摘要的上游包重建该修改。LaTeX 和可视区立即更新同一草稿，MathJax 排版示例合并连续输入，丢弃过期任务。report_equations.presentation 处理显示副本的显式 tag。section_operations（Python/JavaScript）各自消费已有 IR/SourceMap，提供章节范围与操作。outline_tree 只在树结构变化时重建节点，普通输入更新位置与文字。text_snippets 在用户数据区保存声明式内容，插入复用对象粘贴，引用沿原定位链。

## 统一定义与派生缓存

`document_history.py` 通过文档 ID 读取磁盘稿及 `project_commit` 枚举、校验的备份。浏览器的 `document_history.js` 保持只读对照，用户明确选择后调用原载入或编辑事务。磁盘内容摘要和当前会话共同限制异步结果的有效范围。`object_navigation.js` 只消费渲染目录、专题投影和 SourceMap，不另建正文索引。`reference_preview.js` 由编辑预览和离线 Reader 共用，通过 Popover API 与 CSS Anchor Positioning 对已渲染的引用与脚注展示只读预览卡，并在旧浏览器中静默降级。

分屏的输入跟随消费已提交预览的同一 SourceMap，`scroll_follow` 仲裁手动滚动与键入定位。引用选择复用对象目录和章节路径，标签与身份分开；新锚点及其引用在同一 CodeMirror 事务提交。

文档检查面板沿用 `preflight` 的完整文本检查，以当前源快照和渲染模式接收结果。自动刷新与预览排版独立，问题定位复用当前 SourceMap。

document_timestamps消费原report_contract IR和section_operations章节范围，管理可选的源快照绑定时间元数据；日期独立于Markdown，未知历史日期为null。服务草稿、正式保存、CLI受控提交和HTML回编复用同一实现。浏览器document_timestamps只用CodeMirror变更映射已有位置，并渲染对象下方的信息行，不维护第二份正文或时钟规则；显示时间属于不触发内容排版的设置。临时无效对象在原载体仍存在时保留已知时间，真正删除则移除。

pipe_tables持有数学感知的分列、表格范围和序列化，供原Marked表格入口、SourceBlocks折叠及表格窗口共用；Python pipe_table_contract按同一跨语言夹具提供IR。document_search的替换意图由app验证源快照和专题/全文范围后，在原编辑器提交一次事务；阅读和渲染查找没有写入入口。

编辑器字号、自动折行和预览/阅读显示比例归本机视图偏好，与文稿render_options分开；统一选择范围和默认值由product_settings提供。视图适配复用CodeMirror公开扩展、SourceBlocks/SourceMap的原范围和原滚动锚点，字号仅作用正文/标题，缩放层在导出article之外；不改源文、历史、资源、编号或输出模型。公式结构样例复用惰性弹窗与原MathJax缓存，不为每个按钮创建可视编辑器；实际间距/换行仍以TeX进入原公式提交事务。

`release.json`只维护产品版本和包修订，`release_info.py`派生服务、构建与帮助使用的身份；运行界面从health读取同一结果。协议schema和安全信任摘要有独立生命周期，不随产品发布机械变更。

`product_settings.json`只维护产品级选择目录、中文标签、配色样式文件以及新稿／旧工程显示默认值。`product_settings.py`提供不可变Python视图；`tools/build_settings.js`生成不可变的`web/product_settings.js`，构建和文档门禁检查同源。界面主题颜色仍由theme*.css维护；高亮语义颜色/符号映射由product_settings唯一维护；渲染语义仍归原ReportProfile，归档边界不另写主题目录和默认值。

`SourceMap.create`复用已有tokens，位置/行号二分查找，对象身份索引按实际赋值失效重建。app只缓存一个正在编辑的源快照，当前源码映射直接使用该模型；章号和摘要集合由原ReportProfile建立。preview_commit.js在最终提交保留显示签名及上下文一致的安全公式段落，刷新外层范围与数学ID；链接/脚注/复杂对象沿原完整构建及叶节点复用，不增量猜测语义。数学工作集有条数/序列化大小边界，切换文稿清理；宏定义旁路缓存，转换与弹窗共用串行队列。数学排版按时间片让出主线程并核对源/会话，暂存期间不移动当前DOM。Markdown单栏只更新源派生信息，完整导出始终独立构建；目录/定义行更新位置但保持节点。呈现设置写入复用同一请求适配并绑定文稿会话。

源码范围映射同时处理CRLF与Marked行首Tab展开，原文不改写。`rich_clipboard.js`仅适配剪贴板HTML：惰性解析后将正文变成字面文本、图片和表格变成既有对象；`clipboard_document.py`在显式同源粘贴时读取同一Windows快照，优先取得可对应的RTF原图片，或只读取该HTML声明的本地图片。资源校验、身份、草稿暂存与一次源码提交仍由原`object_clipboard`链持有，不另建文稿、编号或保存逻辑。

## 同源桌面宿主

浏览器与桌面共用同一App；`desktop/`只维护窗口、私有preload、固定运行库和更新器。`host_services.py`适配私有PDF和父进程句柄，`portable_host/portable_window`继续拥有页面租约；窗口关闭共用app的原草稿冲刷，不另存正文。`host_capabilities.json`定义核心支持的宿主协议，产品版本仍来自release.json。原build_release可由同一冻结负载生成两端，独立verify_desktop核对最终包与Python/Word组件，详见源码安装说明。

## Word beta 界面适配

word_import.py/web/word_import.js是整篇Word的薄适配：本机选择DOCX、冻结原件及同名来源映射、复用word_export的匹配运行时/Pandoc设置，在隔离子进程调用Bridge from-docx。Bridge消费WPS共享图表布局和hyperlink_ranges，定位可保留的题注和书签，批量转换原生公式。受限JSON通道批量请求当前页面既有组图/表格/公式序列化。读取/待审/取消/失败分别处理，源摘要与暂存校验通过后沿原目录凭据、copy_project_tree和注册机制保存到新工程；登记失败保留完整新目录。进程、请求和快照均有期限，服务关闭/取消清理所属任务。导入/核对窗口共用Word导出的beta徽标构造与主题样式，未可靠映射的对象或目标以诊断返回。

web/word_export.js 管模板选择、生成状态、错误和打开成品；word_export.py 只用标准库管理本机选择凭据、工程模板偏好与独立子进程。studio.py 复用现有 IR、revision 和正式／草稿附件校验冻结快照；独立便携包的 word_support 包含原 Bridge／WPS 核心与四个库，复用自带 Python；同源 browser_model.js 由当前页面提供模型，prepare／提交绑定快照，不另起 Node 或浏览器。原生公式才使用可选 Pandoc。Full 继续支持原完整 CLI。源范围、编号、模板契约和 Word 原生对象规则仍归原项目，不在 HRS 增加第二套编译器。

Bridge 的 `docx_export.py` 在读取页面模型时校验图形结果，装配时复用已解码的图形；模板内章节和列表使用各自的编号实例，由同一处分配新 ID。`ooxml.py` 提供导出与回编共用的正文书签名、无框布局表配置及文档级指纹计算，按区间核对实际 Word 内容。`math_adapter.py` 只适配交给 Pandoc 的 TeX，`math_layout.py` 负责过长编号行间公式的顶层语义分行估算，原始文字继续由 HRS 源文和来源映射持有。

report_workspace.js提供范围/恢复/管理选择与任务进度，report_workspace.py管理有界任务、分块附件和可逆生命周期；studio.py只沿原revision/资源/目录选择接口提交。operations.js集中UI租约和请求期限，避免相互解锁。临时稿默认独立；用户审查差异并确认后，可沿冻结范围/共享定义显式同步，复用原锁/备份/原子保存。独立保存另分配新身份，旧临时稿保留。图片对象转换在确认目录后应用，取消选择不改写源文。preflight.js统一页面输出诊断，Python接口只标出源码契约范围；安装cli委托这些已有读/检查/提交/HTML实现。

## 渲染与输出配置

`web/render_profile.js` 在原有 Marked 和 SourceMap 上派生两模式的章号、摘要范围、HTML 显示策略及 Word 装饰降级，编辑器、阅读包和 Bridge 共用它。`render_profile.py` 验证模式与显示选项，按既有 IR 进行工程标题输出检查。文档检查、HTML CLI 和 Bridge 共用这套规则。只有可删除的手工章号才附带 `heading_prefix`，浏览器在单条和批量修改前都核对当前源码。

`web/color_theme.js`与`color_theme.py`消费统一配色目录，管理工程/草稿配置及临时输出覆盖；theme*.css集中颜色，design_tokens.css只维护尺寸结构。表格命名和简洁操作栏在object_catalog.js，Reader由它与report_reader_core.js经原生成器构建。自由HTML任务的localStorage只记录本机阅读状态，不回写源归档；帮助固定蓝色并沿用原Markdown生成器。

当前发布身份以`release.json`和[当前状态](CURRENT_STATUS.md)为准。本页说明当前程序由哪些模块组成、数据如何流转、各层负责什么。具体语法以[源格式规范](../source_format_v1.md)为准；操作方法见[使用手册](USER_GUIDE.md)，版本演进见[更新记录](CHANGELOG_READABLE.md)。

## 自由台账的派生视图与交付

`web/notebook_view.js` 消费 Marked/SourceMap，派生 H1 专题范围、顶层额外空行和分册定义依赖。`object_catalog.indexSource` 复用编号函数取得全文对象序列，DOM 呈现使用同一序列。折叠、高亮和 SourceMap 共用 CodeMirror 当前快照的结构范围，独立快照各自解析。source_projection.js 一次提交专题范围、脚注和源码装饰，用现有扩展点隐藏范围之外的源码并约束输入边界。脚注面板用同一全文缓冲和范围事务编辑，查找通过已有折叠状态展开匹配区间。source-editor.js 的调整位于 HRS 适配层。分册独立派生编号并复用 HTML 归档。`preview_images.js` 管理懒加载、有界尺寸缓存及原锚点恢复，成功切稿时清理。

`module_exports.py` 暂存已经通过原审计/源资源校验的HTML；全部完成后原子交付一册或ZIP，失败清理自己的临时文件。工程源、历史和共享资源不因分册删除。界面和显式programmatic调用消费同一实现；原单篇HTML CLI、A0和plan/apply契约保持。

## 内置全文查找

`web/document_search.js`提供非模态Ctrl+F／F3查找栏。源码消费现有完整Markdown字符串，复用SourceBlocks折叠记录和CodeMirror范围／选区；正文消费原预览DOM，跨行内节点建立临时Range并以双层原生 `CSS.highlights`（全部匹配与当前匹配）着色，排除隐藏源码及题注镜像重复。查找结果是临时显示状态，不是第二份持久正文或语义解析。`app.js`只负责初始化、视图准备和渲染／修改后的刷新；`document_search.css`仅作用于编辑器查找界面，原Reader／导出CSS和归档语义不变。

## 源码操作、笔记与外链

`web/source_actions.js`通过现有 CodeMirror 视图定位折叠范围，把复制／剪切／删除交回主编辑器和原撤销链。`source_blocks.js`仍输出临时源码范围，原始 HTML 的候选边界由已有 Marked 词法器识别，再平衡外层标签；不建立第二份正文。

`web/note_syntax.js`注册高亮与脚注扩展；八色和清除使用安全源码表示，脚注入口生成源引用/定义；正文、表题和定义由同一个 Marked／安全清洗链渲染，脚注编号按实际引用顺序派生。表格栏镜像题注但不登记额外引用，离线Reader保留语义节点。高亮复杂块保留源码编辑。`render_profile.js`控制工程去装饰，脚注定义和引用由独立Bridge的共用页面模型投影为原生Word脚注；表格编辑器沿原事务提供所有列水平居中。

`web/external_links.js`接管网页链接点击，经同源、显式动作的 `/api/external/open` 请求由本机系统打开 HTTP／HTTPS。独立离线 Reader 只设置新页面打开，不调用本机服务。`app-icon.svg/png/ico`及 manifest 复用已有 R 标记。

离线 MathJax 主包保持 3.2.1，配套本地 `vendor/input/tex/extensions/boldsymbol.js`显式加载；原 TeX 不替换为 mathbf。许可随既有 MATHJAX-LICENSE 分发。

## 内容真源与处理流程

文件基础能力统一在`file_io.py`：摘要、原子替换、独占新文件写入和JSON落盘；调用方继续负责授权、锁、revision和备份。新输出失败只清理自身文件，无法清理时返回残留路径。`asset_validation.py`持有原有图片字节校验与SVG规范化，路径规则继续由`asset_paths`持有。CLI、草稿、配置和正文提交直接调用这些底层实现，不再为基础函数反向导入HTTP服务。

`interface_types.py`只定义传输字段类型，不解析Markdown或重建IR；成功/失败响应以ok区分，保存回执可带warnings，任务状态保留可空error。`web/interfaces.d.ts`由同一声明生成，现有模块审计核对其一致性。`jsconfig.json`对共享请求和操作状态边界做开发期严格检查，不生成运行代码。组件源码及浏览器模型副本的对应关系见源码包`components/SOURCES.json`，原构建与独立发行核对必须检查声明、文件集合与字节，不能跳过整份缺失的声明。

正式内容保存为工程中的 `report.md` 与 `assets/`，或直接编辑模式中显式选择的原 Markdown 文件。编辑器缓冲区用于本次编辑，草稿用于恢复；IR、预览和导出 HTML 都从内容真源派生，不能分别维护成另一份正文。

```text
Markdown 与 assets
  → Python 结构解析 / 校验 → IR 与 Agent 只读结果
  → 浏览器 Markdown 渲染 → 编辑预览 → HTML 导出 / 打印
  → 正式保存、草稿恢复与资源管理
可回编 HTML → 校验归档及资源 → 恢复 Markdown 与 assets
```

Python 和浏览器各有适应运行环境的解析实现，以现行规范及共享用例保持一致。浏览器的对象合法性与派生编号集中在 `object_catalog.js`；离线 Reader 由原有源模块构建，不独立维护第二套编号算法。

## 解析、对象与源码定位

| 模块 | 当前职责 | 输入与输出 |
| --- | --- | --- |
| `report_contract.py`、`object_contracts.py` | 结构解析（含 ATX 与下划线式 Setext `{#sec-…}` 章节边界）、表格／图形／组图契约校验、依赖和引用检查 | Markdown、可选资源目录 → `engineering-report-ir-v1` |
| `pipe_table_contract.py`、`equation_contract.py` | 原生管道表、块公式契约 | 原文 → 结构与源范围，保留原始定界符 |
| `html_assets.py` | HTML IMG 附件发现，复用原路径和附件校验，不渲染或编号 | HTML 属性 → 原附件依赖 |
| `reference_context.py` | 屏蔽代码、URL、数学等非引用上下文 | 原文 → 等长扫描上下文 |
| `web/source_blocks.js`、`web/source_map.js` | 专用块/GFM 扫描、UTF-16 定位、快照范围检查 | Markdown 与 Marked token → 源范围 |
| `web/object_catalog.js` | 浏览器对象合法性、编号和 DOM 对象索引 | 结构对象/渲染节点 → 统一对象目录 |
| `agent_readonly.py` | 本地 A0 九种只读查询（含 `sections` 章节索引与 `get-section` 单节原文投影，与写入计划共用 `section_operations.py` 的路径、标题 ID 和快照序号定位） | 指定文稿 → stdout JSON，不写工程 |
| `block_cli.py`、`project_commit.py` | 快照约束的单处/多处批次 plan/apply，以及编辑器共用的锁、备份、原子提交 | plan只写新候选；显式apply才更新report.md，资源不隐式混写 |
| `fast_preflight.py` | 纯 Python 源码与附件快检（`hrs check --fast`）与 `fix_hint` 提示 | 工程或 Markdown → `hrs-output-preflight-v1` |
| `agent_project.py`、`hrs_mcp.py` | 新工程初始化、受控附件入库、对象模板、随包 `hrs-report` 技能导出、Word 桥接 CLI 与零依赖 STDIO MCP 服务 | CLI 参数或 JSON-RPC 2.0 STDIO → 结构化回执，`hrs_plan` 与 `hrs_apply` 严格分离 |
| `object_clipboard.py`、`web/object_clipboard.js` | 对象片段身份映射、资源打包及草稿暂存适配 | 消费原IR/源范围；不创建另一份正文模型 |

稳定 ID 标识对象，源码范围绑定同一份快照，显示编号按有效对象顺序派生。普通段落和匿名表格不强制分配 ID；目前没有完整的逐段行内 AST。Agent 的调用、冲突拒绝和范围条件统一见[规范第6节](../source_format_v1.md)。

## 编辑与预览

| 模块 | 当前职责 |
| --- | --- |
| `web/safe_html.js` | 预览、表格行内、阅读包共用的惰性 HTML 标签/属性/样式白名单，不改源文 |
| `web/app.js`、`web/editor_chrome.js`、`web/project_lifecycle.js`、`web/reference_commands.js`、`web/vendor/source-editor.js` | 主界面调度、弹窗／撤销历史与菜单栏、文档载入／保存／恢复／导入／临时工程页生命周期、对象派生编号与引用／插入命令及 CodeMirror 编辑 |
| `web/math_typeset.js`、`web/table_cards.js`、`web/figure_dialogs.js`、`web/preview_editor.js`、`web/preview_navigation.js`、`web/document_check_ui.js` | 有界 MathJax 缓存与时间片排版、表格卡片与无损互转、单图／组图／流程图弹窗与粘贴上传、分屏行内可视编辑与题注编辑、视口锚点与跨栏定位跟随、实时文档检查与快捷修复 |
| `web/pipe_tables.js`、`web/report_tables.js`、`web/table_editor.js` | GFM/增强表模型、粘贴与逻辑网格操作、临时表格编辑窗口 |
| `web/report_layout.js` | 组图围栏解析、验证与序列化，以及 ATX／Setext 章节 `{#sec-…}` 锚点解析 |
| `web/list_styles.js`、`web/report_equations.js`、`web/table_content.js` | 列表显示样式、块公式、表格单元格文本/数学分段 |
| `web/mermaid_renderer.js`、`web/vendor/pele/` | 本地完整Pele渲染Mermaid源文，缓存布局、统一主题及MathJax公式；预览、编辑窗口、阅读包共用，HTML使用可随阅读主题显示的独立SVG，PDF/Word固定最终配色 |
| `web/diagram.js`、`web/diagram_layout.js` | 既有基本流程图模型与源码保真的位置注释；对完整引擎生成的SVG应用位置并连接拖动事件，连线/箭头随节点更新，预览和输出共用；不是第二个渲染器，Flow子集不决定完整渲染范围 |
| `web/inline_formula.js`、`web/code_highlight.js`、`web/dialogs.js` | 行内公式插入、基础高亮和共用确认窗口 |
| `web/design_tokens.css`、`web/surface_components.css`、其他现有 CSS | 共享样式与编辑/打印/阅读布局 |

模型助手返回结构或源码片段；程序可用block_cli生成候选，再由显式apply提交。预览折叠、工具栏、阅读导航和代码卡片属于显示层，不产生新的 Markdown 对象。复杂内容继续保留原文，不用可视化近似结果覆盖源内容。

## 本地服务、保存与文档生命周期

`studio.py` 的 `StudioServer` / `Handler` 提供本机 HTTP 路由与正式保存锁协调，具体领域实现拆分至 `export_audit.py`（离线 HTML 安全审计、无头 PDF 打印与新建模板）、`studio_notices.py`（Word 导入与导出告警加载）、`studio_uploads.py`（图形上传解码、剪贴板原生图像与草稿／工程附件暂存）、`studio_projects.py`（工程选择／迁移、直接 Markdown、本地／Word 导入、只读阅读包与素材回收区）及 `studio_exports.py`（只读快照核验、HTML／分册／PDF／Word 导出与临时工程页事务）。正式保存复用已有 revision 冲突检查和原子写入；自动草稿独立于正式 `report.md`。`project_workspace.py` 负责工程路径、注册与显式复制/迁移。

`markdown_file.py`只适配显式选择的无附件文件位置；原文件是唯一正文，应用数据区只持有位置索引、meta、锁和保存备份。`StudioServer.source_path`区分文件来源与工程report.md，原上下文/编辑/导出链共用；HTML/PDF通过output_path选择同目录。转工程复用原目录凭据和创建过程。附件判断仍消费report_contract/object_clipboard；没有第二套Markdown解析或编号。

直接文件保存的换行序列化只由markdown_file.encode_saved_text持有，网页Enter与API请求共用。保存回复携带实际正文；app复用SourceBlocks的UTF-16换行映射同步当前缓冲/光标/历史与专题，不复制一套文件格式规则，不改原CodeMirror运行负载。

`portable_host.py` 启动服务并选择浏览器，`portable_sessions.py` 管理窗口租约与断开超时，`portable_transport.py` 负责本地控制消息。便携版使用随包 Python 和原启动脚本。服务生命周期能力已存在，不能因尚无 Agent 写接口就另建一套服务或保存机制。

帮助页由现有静态路由提供：`/web/` 是前端资源，`/docs/` 是限定类型的只读文档，另有三份明确公开的根文档。文档路由不允许写入、路径越界或读取程序文件。它不等于 Agent HTTP RPC。

## 图形资源与安全边界

- `clipboard_graphics.py`：Windows 图形剪贴板读取，保留 EMF 原件并生成预览。
- `pdf_graphics.py`：PDF 校验与第一页 PNG 预览，保留原 PDF；实际 DPI/像素信息随预览保存。
- `svg_prolog.py` 与服务内既有 SVG 校验：安全处理 SVG，不抓取外部 DTD。
- `asset_housekeeping.py`：显式检查未使用素材，按资源组移入项目回收区或恢复；确认后按完整扫描快照清空回收批次，拒绝未知文件、链接、内容变化和当前文稿/草稿引用；文件占用时保留可重试状态。常规保存/导出不自动清理资源。
- `vector_conversion.py`：保留的可选 EMF→SVG 实验工具，不是当前默认导入流程。

预览图和 `sourceAsset` 原件分别负责显示与追溯。资源处理受路径、格式、大小及既有验证约束；编辑器不解释图片中的工程参数。

## HTML 导出、阅读与回编

`web/html_exporter.js` 与 `web/app.js` 组织现有渲染、单文件／专题分册 HTML 导出、打印／PDF 快照及导出窗内的可选素材整理流程；`web/export_rendition.js` 处理输出画质，`web/export_archive.js` 构造/读取可回编归档及 SHA-256 校验。导出的单文件 HTML 可以是纯阅读版或可回编版；只有有效可回编归档才能恢复完整源文和必要原件。

`web/report_reader_core.js` 与对象目录、引用预览卡、生成的product_settings及color_theme经 `tools/build_reader_bundle.js` 生成 `web/report_reader.js`，提供可折叠章节目录树、正文全文搜索（计数、上下跳转与渐进 `CSS.highlights`）、对象导航、引用/脚注悬停预览、复制/折叠、图片放大和离线配色。color_theme按同一目录封装带选择器的主题CSS，阅读器只切换显示属性；选择按文稿快照存于本地浏览器，不改归档源稿。SVG使用原主题映射和几何，不需要在HTML中附带图形排版引擎。报告目录覆盖H1—H6，锚点在原导出链生成；预览与导出深层标题字号由各自既有CSS按正文基准控制。它增强已渲染 DOM，不修改 Markdown，也不生成 Word 语义。`reading_pack.py` / `web/reading_pack.js` 是独立的只读 ZIP/目录阅读功能，不自动合并当前工程。

## 帮助构建、模块索引与验证入口

在完整独立源码的 `app/` 目录执行下列检查。三合一 TestOnly 按包根 `run.cmd check` 检查现行资料，不要求它未附带的历史档案；Clean 没有测试，请使用同批测试包：

```powershell
python tools/audit_modules.py --check
node tools/build_readable_docs.js --check
python tools/maintain_docs.py --check
```

`docs/MODULE_CATALOG.json` 是 `audit_modules.py` 生成的逐模块用途、入口、输入/输出、状态影响及哈希索引；本页提供总览，不复制那些指纹。索引不是可随意导入的通用 API，浏览器 IIFE 和 Windows 平台模块仍有运行条件。

`tools/build_readable_docs.js` 使用随包 Marked、Reader 和共用样式，由七份 Markdown 生成十一份帮助 HTML；正文只在 Markdown 维护。Python-only 文档检查可在便携包中运行；Node 用于源资源生成检查。源码根 `tools/run_checks.py` 组织产品专项和回归，普通使用不需要测试依赖。

## 程序接口与独立下游

编辑器 Agent 提供 A0 只读查询；块修改通过已有plan/apply先审查差异，再按源快照和资源约束显式提交。programmatic上下文提供原浏览器薄入口，html_cli.py以私有快照/临时服务调用同一渲染和归档链，导出或恢复到新路径并返回JSON；桥接的HTML命令委托它。可选Playwright依赖与本机浏览器条件见README，普通编辑器上下文保持。批量与独立下游的后续工作按[短期计划](SHORT_TERM_PLAN.md)推进。

Word/WPS 编译与逆向识别由独立项目负责，独立桥接试用包消费本项目接口并接入 WPS 模板/Scanner。可用数据、命令和已知限制见[Word/WPS 下游数据接口](WORD_COMPILER_HANDOFF.md)；机器交接索引为 `docs/WORD_IR_HANDOFF.json`。编辑器自身不实现 DOCX/OMML 编译，不承诺任意排版往返。

实际完成度和验证边界见[当前状态](CURRENT_STATUS.md)；长期方向见[长期路线](LONG_TERM_ROADMAP.md)。

## 产品测试

源码tools/test_catalog.py持有功能归属、具名用例与保留分组别名，run_checks生成去重计划并持有结果分类，Source/Full共用；run_python_tests仅执行明确选择并隔离所需运行时。tests/browser_support复用实际StudioServer，逐用例隔离context/工程/草稿，清理失败现场，不把模拟API当真实服务。纯测试依赖不进入普通运行包。

产品测试入口与所需环境见源码README_TESTS。测试程序不参与实际文稿转换。

## 混合粘贴的数学适配

clipboard_math.py 将同一次 Word/WPS 原生选择中的数学位置绑定到 HTML 图像，核对源文字、数量和关系。legacy_math.py 为剪贴板与 Bridge 提供同一套 Equation Native MTEF3／MTEF5 字节读取。Bridge 使用 WPS 扫描得到的内嵌流和书签，按正文位置还原公式。OMML／MathML 由 Bridge MathAdapter 批量转换。rich_clipboard 将匹配的 TeX 接入原对象片段，资源、身份及一次提交由 object_clipboard 持有。编号归 object_catalog 和 report_contract，显隐由文稿的 render_options 决定。
