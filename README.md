# 研衡 StatDesk 1.1.0

> [!IMPORTANT]
> **执行统计分析必须调用本机安装且已授权的 SAS 9.4（含所需的 SAS/STAT 模块）。** Windows 工作台通过隐藏批处理调用本地 SAS，默认无需打开桌面 SAS。缺少 SAS 时无法运行分析、质控或生成变量字典。语言模型仅辅助选择工具和配置参数。

从 GitHub 下载的是源码，未包含 SAS、模型权重、API 密钥或运行数据库。请先按[源码运行与验证](#八源码运行与验证)安装依赖，再按[SAS 配置说明](#二sas-如何运行)核对本机路径。启动后在「SAS 连接」中运行连接测试。使用本地模型或离线工具无需 DeepSeek 密钥。

Windows x64 生物统计工作台，供 CRO 统计部门在受控单机上试用。分析员用中文描述任务，核对变量、人群、访视、对照组和统计方法，再提交给本机 SAS 9.4。统计师可以逐项检查程序、日志、输出和复核记录。

**数据范围**　首次打开仅提供虚构的 HZN-204 项目。如需使用机构数据，请先完成机构审批和验证，指定授权设备、去标识化要求、备份位置与访问人员。数据库和导出文件未启用应用层加密。当前版本没有经过机构计算机化系统验证、电子签名验证或监管递交验收。

## 一、开始使用

1. 将 Windows 压缩包完整解压到有写权限的受控目录。保留 `StatDesk.exe`、`_internal`、`local-model` 和 `licenses` 的相对位置。双击 `StatDesk.exe`，默认浏览器会打开 [本机工作台](http://127.0.0.1:18765/)。重复双击可重新打开已启动的工作台。
2. 选择「SAS 连接 → 运行连接测试」。测试使用 `SASHELP.CLASS` 执行 `PROC TTEST` 并检查日志。需有有效的 SAS 9.4 和相应 SAS/STAT 授权。程序不含 SAS 安装文件。缺少 SAS 时可查阅已有结果、检索文档，不能执行分析或生成新变量字典。
3. 模拟演练时选择 `ADSL.csv`，点击「做协方差分析」。在建议卡片上点「设置参数」，核对下表后点「确认并运行 SAS」。结果页面可以查看原程序、日志与 SAS 图形。末尾「参数与版本追溯」显示输入和输出校验值。
4. 从「分析记录」打开原记录。选「复用参数」可调整设置并保存为新版本。选「SAS 复算」会按原快照和参数重跑，并用 `PROC COMPARE` 比较原输出与复算输出。复算不修改原记录。
5. 关闭浏览器后本机服务仍在运行。演示用户或管理员可点「使用帮助 → 退出程序」，释放本机模型并使会话失效。已创建账户时可从左下角退出登录。

### 模拟项目操作卡

[演示方案](examples/HZN-204/HZN-204%20演示方案%20v1.0.txt)和 [ADSL](examples/HZN-204/ADSL.csv)、[ADAE](examples/HZN-204/ADAE.csv)、[ADVS](examples/HZN-204/ADVS.csv) 均为虚构示例，字段借用常见命名。模拟数据没有完成 CDISC 一致性认证。

| 要试的任务 | 数据与参数 | 检查点 |
|---|---|---|
| 查找主要终点定义 | 输入“查找主要终点定义”，展开命中的方案原文 | 第 12 周收缩压变化 CHG，单位 mmHg |
| 数据质控 | ADSL，唯一键 USUBJID，全部记录 | 160 行，14 列，44 个缺失单元格，重复键多余行 0 |
| 基线汇总 | ADSL，FASFL=Y，TRT01P，AGE、BMI、BASE，分类变量 SEX | 两组各 76 人，显示总体列 |
| 主分析 ANCOVA | ADSL，FASFL=Y，TRT01P，对照为安慰剂组，CHG，协变量 BASE | 每组排除 3 例缺失，各纳入 73 人 |
| 多访视 MMRM | ADVS，PARAMCD=SBP，FASFL=Y，TRT01P，CHG，BASE，AVISIT 按第 4 周、第 8 周、第 12 周排序 | 模型 152 人，450 条观测，目标为第 12 周 |
| 时间至事件 | ADSL，FASFL=Y，TRT01P，AVAL，单位天，CNSR=0 事件、1 右删失 | 107 个事件，45 个删失，图中十字为删失 |
| 二分类应答 | ADSL，FASFL=Y，TRT01P，RESP，Y 事件，N 非事件 | 对照组 13/73，试验组 22/73 |
| 治疗期不良事件 | ADSL，SAFFL=Y，TRT01A，关联 ADAE，USUBJID，TRTEMFL=Y，AEBODSYS、AEDECOD | 安全集 158 人，58 人发生 TEAE，共 114 条记录 |
| 独立样本均值比较 | ADSL，FASFL=Y，TRT01P，CHG | Welch 双侧检验，不校正基线 |
| 样本量 | 差值 5，共同 SD 10，双侧 α 0.05，把握度 0.80，脱落率 0.10 | 每组可分析 64 人，每组入组 72 人 |
| SAP 工作表 | 填写方案版本与 12 项统计分析计划内容 | 空项保留待确认，未补全时无法提交复核 |

模拟方案以 ANCOVA 为主要分析。MMRM、样本量和其他例子用于工具验证，不据此改变主要分析或作疗效判断。数值和验证边界见 [验证记录](VALIDATION.md)。

## 二、SAS 如何运行

工作台使用本机 SAS 的 `-SYSIN` 批处理入口。每个任务使用独立目录、临时 WORK 和 SASUSER、空的自定义启动文件及 UTF-8 配置。批处理通过 `-NOTERMINAL -NOSPLASH -NOSTATUSWIN -NOICON` 关闭启动画面和状态窗，进程以 Windows 隐藏方式启动，禁用 XCMD。有关后台选项见 [SAS 9.4 Companion for Windows](https://support.sas.com/documentation/cdl/en/hostwin/69955/HTML/default/p16esisc4nrd5sn1ps5l6u8f79k6.htm)。

- 默认程序为 `E:\SAS\SASHome\SASFoundation\9.4\sas.exe`，默认配置为同一安装目录的 `nls\u8\sasv9.cfg`。工作目录须为可写的英文路径。本机实测版本为 `9.04.01M2P07232014`。
- 参考原项目 `E:\SAS\codex-sas-research\sas-bridge.ps1`。脚本可用时，「检查桌面会话」读取状态。「程序 → 在桌面 SAS 查看」仅按用户点击将程序送入现有空闲编辑器。需要一个已打开的空闲 SAS 桌面会话和可用的 SAS.Application。工作台不会自动打开桌面会话，也不会向该会话自动提交代码、清空日志或修改 WORK。查看程序会在本机数据目录的 `programs` 中保留副本。
- 模型只能提议工具。运行前由服务器校验参数并从随附模板生成 SAS 程序，不执行语言模型写出的任意脚本。每个作业最多 240 秒。工作台检查进程退出码、作业标识、UTF-8、SYSCC、SYSERR、错误、警告、部分异常 NOTE、必要输出及各方法的一致性条件。未通过时不创建结果，已启动作业的阻断日志可从「操作日志」查看。
- SAS 负责所有统计计算、变量字典、质控统计、样本量、表格数值、KM 坐标和图形。应用负责文件解码、字段映射、输入暂存、结果解析、报表排版与账户管理。统计分析计划工作表由 SAS 整理章节并标记缺项，其内容仍须统计师编写。
- SAS 生成原始 ODS HTML 和 SGPLOT PNG。Word、RTF、Excel 从 SAS 输出排版。当前 SAS 安装使用原生 ODS RTF 时出现 EMF 字体错误，因此 RTF 采用应用排版并嵌入 SAS 图形。未修改系统字体或 SAS 安装。

如 SAS 安装位置不同，可在 PowerShell 为当前启动进程指定路径，目录须预先存在。

```powershell
$env:STATDESK_SAS_EXE = 'C:\Program Files\SASHome\SASFoundation\9.4\sas.exe'
$env:STATDESK_SAS_CONFIG = 'C:\Program Files\SASHome\SASFoundation\9.4\nls\u8\sasv9.cfg'
$env:STATDESK_SAS_TEMP = 'D:\StatDeskTemp'
$env:STATDESK_HOME = 'D:\StatDeskData'
.\StatDesk.exe
```

`STATDESK_SAS_BRIDGE` 可选，用于指定经机构审核的桥接脚本。没有脚本时，导入、批处理和导出均可独立运行。端口冲突时使用 `.\StatDesk.exe --port 18766`，通过 `--data 目录` 指定另一个数据目录，`--no-browser` 仅启动服务。

## 三、本地模型与 DeepSeek 联调

| 模式 | 使用方式 | 数据边界 |
|---|---|---|
| 随附 Qwen | 默认使用 Qwen2.5-0.5B-Instruct Q4_K_M，首次提问按需加载，CPU 推理 | 本机回环地址，llama.cpp 离线运行，服务退出后停止 |
| 离线工具 | 无需模型，按关键词提议方法，也可直接打开统计工具 | 不访问模型服务 |
| Ollama | 「模型设置」选择 Ollama，默认端口 11434，获取模型列表并选择已在本机部署的模型 | 使用 `/api/tags` 和 `/api/chat`，过滤可识别的云端标签 |
| OpenAI 兼容服务 | 使用 LM Studio、llama.cpp 或其他本机推理服务，填写端口与模型 ID | 使用 `127.0.0.1` 上的 `/v1/models` 和 `/v1/chat/completions` |
| 机构内网 | 管理员在启动环境配置 `STATDESK_LAN_URL`，仅登录后可用 | 只接受私有 IPv4 与 `/v1` 根路径，须核实模型实际部署、传输安全和日志留存 |
| DeepSeek | 演示项目中「模型设置 → 打开测试」，每次选一条固定模拟题，填写临时密钥 | 只向官方接口发送固定虚构问题与列名，不能选择正式项目、资料或当前聊天作为测试输入 |

模型协议参考 [Ollama Chat](https://docs.ollama.com/api/chat)、[LM Studio 兼容端点](https://lmstudio.ai/docs/developer/openai-compat)、[llama.cpp Server](https://github.com/ggml-org/llama.cpp/tree/master/tools/server) 和 [DeepSeek JSON 输出](https://api-docs.deepseek.com/zh-cn/guides/json_mode/)。服务支持 JSON Schema 时保留「约束 JSON 输出」。小模型会选错方法，工作台核对明确的方法关键词并显示修正标识，模糊请求须由统计师确认。

- 提问会给配置的本地或内网模型发送问题和最近对话。开启「引用资料」且检索命中时，追加列名和相关片段。不会自动附加数据行。以「查找」「查阅」「检索」开头可直接检索当前项目原文，不调用模型。手动粘贴到问题框的内容属于用户输入，切勿粘贴密钥、身份信息或未获授权的数据。
- 切换项目、数据集或模型后清空当前对话。浏览器本地存储只用于界面选项，如当前项目 ID、模型 ID、端口和输出模式。自建模型的实际网络转发和日志由部署方负责，需要另行核验。
- 可选 `STATDESK_LOCAL_KEY` 仅供同时指定的 `STATDESK_LOCAL_KEY_PORT` 使用，`STATDESK_LAN_KEY` 仅供配置的内网端点使用。请由机构凭据管理系统提供密钥，避免写入脚本、项目文件或命令历史。浏览器 DeepSeek 测试不保存密钥，使用网页版时每次手动输入。
- 随附模型来自 [Qwen 官方 GGUF 仓库](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/main)，运行时为 [llama.cpp b13743](https://github.com/ggml-org/llama.cpp/releases/tag/b13743)。许可见 `licenses` 和 `local-model/llama`。


## 四、项目与资料

点击「新建项目」可完成首次本机管理员设置，随后创建内部项目。无预置管理员口令。账户名 2 至 40 个字符，口令至少 10 个字符。会话有效期 8 小时，当前版本没有在线口令找回。管理员在「成员管理」创建统计分析员、独立复核员并按项目授权。复核员可以查看记录、查看数据、运行同程序复算和导出统计结果，无权导入、改参数建分析或下载含输入的受控复算包。演示项目对已登录账户开放，请只在其中使用虚构信息。

| 输入 | 约定 |
|---|---|
| 分析表 | CSV、TSV、单工作表纯值 XLSX、单数据集 SAS7BDAT / XPT。每个文件至多 16 MB，10 万行、300 列、150 万单元格以内。首行为唯一列名，支持 UTF-8 和 GB18030 文本。 |
| 数据规范化 | 去除首尾空格，空白和单独的英文句点作为缺失，全空行跳过。保留文本型编号前导零。Excel 数字格式中的前导零需要在源文件中转为实际文本。数值列在 SAS 端使用 BEST32. 读取，超长或非数值会阻止相关分析。 |
| SAS 数据文件 | 用 pyreadstat 读取为规范化快照，再交本机 SAS。用户定义格式目录、原始 SAS 标签、特殊缺失的业务含义不自动移植。日期、编码、特殊缺失及单位须先在源数据和数据字典中核对。 |
| 项目文档 | 文字版 PDF、DOCX、TXT、Markdown。保存提取的片段和文件散列。Word 按正文或表格定位，PDF 按页定位。扫描件需先在本机完成 OCR。 |
| 数据留存 | 默认放在程序旁 `data/workspace.sqlite3`，也可配置 `STATDESK_HOME`。保存规范化表、字典、资料片段、程序、日志、结果、复核信息及账户记录。原始文件由项目档案另行保管，建议关停服务后备份整个数据目录并验证恢复。 |

程序按部分常见敏感表头拦截导入，无法识别所有身份信息。须按机构 SOP 去标识化并核对盲态。只在受控设备上使用，限制系统目录权限，启用磁盘加密，避免同步至个人网盘。受试者编号、分组、稀有事件、题名、筛选条件、日志和导出图表本身也属于项目资料。

## 五、统计方法边界

- 结构质控统计字段缺失、类型、不同取值数、联合键缺失与多余重复行、分组一致性和部分常见标记编码。长表请显式选择联合键。该工具不覆盖全部 CDISC 规则、医学编码审阅、源数据核查和跨域业务规则。
- 基线表按组及总体给出 n、均值与样本 SD、中位数与四分位数、范围、缺失数。分位数使用 SAS QNTLDEF=5。分类百分比分母包括缺失者，缺失单列。类别上限 50，治疗组上限 12，汇总列保留名称「总体」。
- ANCOVA 使用 PROC GLM，治疗组为分类变量，调整一个连续基线，共同斜率及同方差假设需单独检查。Welch 使用 PROC TTEST 和 Satterthwaite 自由度。二分类使用 PROC FREQ 双侧 Fisher 精确检验、组内 Wilson 区间、Newcombe 风险差区间。差值方向为试验组减对照组，二分类报告用百分点，数值输出和图轴按比例标识。
- 以上两组比较及生存分析均要求筛选后每人一条记录，按完整病例处理并报告排除数。两组必须包含指定对照组。生存分析使用 PROC LIFETEST，支持右删失、Kaplan–Meier、未分层双侧 log-rank，中位时间和区间取自 Quartiles。按时点前仍在险的人数报告，未达到或不可估记 NE。无有效事件、无可比较的两个结局水平时会停止相应比较。
- MMRM 使用 [PROC MIXED](https://documentation.sas.com/api/docsets/statug/14.3/content/mixed.pdf?locale=en)，两组、2 至 8 个有序基线后访视。固定效应含组别、访视、两者交互、连续基线及基线与访视交互。以受试者为重复测量单位，非结构化协方差、REML、Kenward–Roger 自由度。给定协变量和既往观测后假设随机缺失，使用选定访视中变量完整的记录。同人同访视不得重复，组别与基线应保持一致。检查拟合状态、Hessian 和可估性。多访视结果未做多重性校正，目标访视应预先指定。
- TEAE 使用筛选后受试者表中的安全集作为分母，关联事件表，报告任何事件、SOC 及 SOC 内各 PT 的去重人数和事件次数。按已提供的治疗期标志与术语统计，不推导发生日期、治疗期或医学编码。无匹配治疗期标志时会要求核对源数据。
- 样本量使用 PROC POWER 的两独立样本等方差双侧 t 检验，1:1 分配，每组先确定可分析人数，再按脱落率向上取整。仅适用于当前设计假设。
- 比较结果均使用未调整的双侧 95% 区间和相应检验。Cox、非劣效、等效性、多重插补、复杂随机化、分层和多重性控制等未提供专用分析模板。需要这些方法时，保留已批准的分析目标并另行按方案编程验证。

## 六、输出、复核和追溯

| 项目 | 内容 |
|---|---|
| 程序、日志 | `analysis.sas` 与 `analysis.log`，可查看和下载。程序使用固定别名，`columns.json` 保存与原始列名的映射。 |
| SAS 存档 | `manifest.json` 记录方法、参数、时间、版本、输入、文件散列和作业状态。另含程序、日志、原生 `tfl.html`、有关的 `procedures.html`、数值 TSV、适用的 `figure.png`。常规存档不附输入表，统计输出、日志和方案内容仍须受控。 |
| 报告 | RTF、Word、Excel、JSON。报告尾部或追溯页给出生成时间、分析集、参数、作业标识与复核信息。Word 与 RTF 嵌入相同的 SAS 原图。Excel 保留 KM 逐时点数值，使用 `numbers.tsv` 核对 SAS 输出精度。 |
| 含输入的受控复算包 | 「参数与版本追溯 → 导出受控复算包」需二次确认。按原程序重建输入并校验散列，含 `replay`、`original.zip` 与 `README.txt`。输入为规范化后的实际作业输入。仅在获授权的内部目录解压，TSV 用纯文本方式检查。 |
| 同程序复算 | 匹配快照和软件版本后，重新执行 SAS，按原顺序逐行比较全部输出 TSV。复算记录保留 PROC COMPARE 标记和原记录链接。它检查可复现性，不能发现两次执行共享的程序错误。 |
| 独立复核 | 正式项目先填写输出编号、方案或 SAP 版本，涉及分析表时填写分析人群与数据截止日期。作者提交后由另一名获授权的复核员或管理员核对并记录结论和依据。通过前必须确认复核清单，退回后新建版本。 |

建议提交前核对方案和 SAP 版本、盲态、数据截止、分析人群、访视窗、对照方向、单位、分母、缺失和伴发事件处理、模型假设、多重性、程序日志、表图编号、脚注与独立质控记录。演示项目不可签发。输出编号是可编辑的演示模板，具体编号、精度、版式和签批按申办方要求执行。

## 七、行业依据与适用范围

- 使用 [ICH E9(R1)](https://www.fda.gov/regulatory-information/search-fda-guidance-documents/e9r1-statistical-principles-clinical-trials-addendum-estimands-and-sensitivity-analysis-clinical) 的估计目标和敏感性分析框架组织 SAP 章节。工作表保留待确认项，具体策略由项目统计师事先确定。
- 参照 [ICH E3](https://database.ich.org/sites/default/files/E3_Guideline.pdf) 组织研究标识、人群、分析方法、支持性输出和解释性脚注。本程序没有生成完整 CSR、全部个案列表或注册申报数据包。
- 参考[药物临床试验数据递交指导原则（试行）](https://www.nmpa.gov.cn/directory/web/nmpa/images/obbSqc7vwdm0ssrU0enKb7dtd29u9a4tbzUrdTyo6jK1NDQo6mhty5wZGY%3D.pdf)及 [CDISC ADaM](https://www.cdisc.org/standards/foundational/adam) 的可追溯思路，记录输入版本、分析参数、程序、输出和复算关系。原始数据到分析数据集的派生、Define-XML、ADRG、SDTM/ADaM 一致性校验和申报格式仍需另行完成。
- 参照 [ICH E6(R3)](https://www.ema.europa.eu/en/ich-e6-good-clinical-practice-scientific-guideline) 对数据治理与计算机化系统的关注，提供本机权限、操作日志和复核步骤。现有日志保存在 SQLite 内，拥有文件权限的人员仍能修改数据库。散列检查用于发现变化，未实现不可篡改审计、受监管电子签名、集中身份管理及机构级验证。

## 八、源码运行与验证

源码版建议使用 Windows x64 的 CPython 3.12。以下命令在源码目录执行。安装阶段需访问受信任的 Python 包源。工作台运行时无需联网获取依赖。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe run.py
```

源码版从 `local-model` 加载随附运行时，也可用 `--runtime` 指向发行版中的同名目录。没有运行时目录时可选离线工具、Ollama 或兼容接口。用 `python prepare_demo.py` 可由本机 SAS 重建模拟数据、变量字典与样例文件。

```powershell
.\.venv\Scripts\python.exe -m pytest -q
$env:STATDESK_TEST_SAS = '1'
.\.venv\Scripts\python.exe -m pytest -q -s
.\.venv\Scripts\python.exe build_windows.py --model .\local-model --distpath .\dist-new
```

`build_windows.py` 需要新的输出目录，避免覆盖现用数据库。省略 `--model` 可打包不含推理运行时的版本。`check_deepseek.py all` 在交互式终端隐藏读取密钥，仅测试三道固定模拟题，涉及外部 API 计费，常规测试无需调用。运行前应先确认当前机构的数据出境、云服务、软件授权及验证要求。
