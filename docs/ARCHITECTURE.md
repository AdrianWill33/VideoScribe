# 技术架构与维护

先读 [开发约定](../AGENTS.md) 与 [产品需求](../PRD.md)，用户操作见 [README](../README.md)，缺口见 [验收记录](VALIDATION.md)。本项目使用 Windows x64、Python 和 Tkinter 桌面窗口，无常驻服务器。

## 目录和边界

| 位置 | 责任 | 跨机器处理 |
| --- | --- | --- |
| 根目录与 docs/ | 窗口入口、启动与修复、两份依赖、五份正式文档 | 随源码迁移 |
| scribe/ | Python 模块、catalog.json、程序图标、samples 中的参考文本和六段自建合成语音 | 应用和源码都需要 |
| tests/ 和 tools/ | 离线测试、构建脚本、启动器、诊断与复测 | 随源码迁移，发行仅取启动器及 selfcheck.py |
| data/ | 当前程序私有配置、归档、受管资源和临时任务 | 不入库，不进入任何构建清单 |
| .venv/ | 本机开发环境，内部有 Python 的绝对路径 | 在新机重建 |
| .lab/rc1-runtime/ | 从迁移包单独提取的 Python 3.11 和依赖，不含应用源码 | 仅保留作历史对照，不作为启动或构建输入 |
| .lab/python/ | 独立发行构建环境 | 由 prepare.ps1 重建，不依赖开发虚拟环境 |
| dist/ | 两个 ZIP、校验文件、可运行目录 | 只按用途复制 ZIP，校验文件可随带 |
| 本地备份及其他 .lab 内容 | 历史资料、独立测试资产，非构建输入 | 不随包迁移，勿整目录清空 |

## 从输入到落盘

1. 源码通过「启动 VideoScribe.cmd」调 runtime.cmd，使用项目 .venv 下的 64 位 Python 3.14。直接执行 start.pyw 或从旧快捷方式进入时，优先转交项目虚拟环境的 pythonw.exe。便携版由 [Launcher.cs](../tools/Launcher.cs) 编译的入口以程序所在目录定位 runtime 和 app，清理继承的 Tcl/Tk 路径，使用 `-E -s -B -X utf8` 启动。两者进入 scribe.app.main。界面由 app、widgets、center、reader 和 theme 组成。app 在同一个根窗口内切换采集、设置、本批和试用结果页，保留原队列和输入控件。center 中的校验详情沿用设置内容区。阅读器为独立只读窗口。
2. intake 本地检查多行输入，document 规范化平台、视频 ID 与分 P。jobs.Scheduler 按序消费视频队列，安装与试用另有队列。批次字典保存去重和故障组合，界面行用 uid，尝试用独立 token，进程事件和 UI 对象都要匹配当前尝试。Tk 主线程轮询，不在后台更新控件。
3. jobs.invoke 在应用根目录用同环境的 python.exe 启动 `-m scribe.worker`，按行交换 JSON。fetch 经 network 限制地址、重试、验证跳转和分块下载。sources 负责 YouTube 的 yt-dlp 与 Node、B 站接口和分 P 身份，selection 与 captions 负责人工优先、排除翻译、同语言空档交叉检查及 VTT/SRT/JSON 解析。合格字幕直接返回文稿，不进入媒体路径。
4. 无有效字幕或强制转写时，speech 核对独立音轨、调用 model.plan、检查磁盘并通过 imageio-ffmpeg 转换为单声道 16 kHz、16 位 PCM。父任务持有临时目录，infer 子进程仅接收本地音频位置和推理计划，不需要来源链接。speech.chunks 按清单预算取窗口，寻找低能量切点，无停顿保留重叠。按有效采样区间检查覆盖。可疑段最多拆两级，去重一次，排版禁用滚动合并。只有数字全零直接视为静音。
5. 取消停止对应子进程树，终态前释放任务目录。只有有效尝试经 jobs.commit 提交，document.render 校验来源和正文，同目录临时写入、刷新、再以不覆盖方式提交。提交前取消无成稿。保存错误保留会话内原结果，用 saving 分支仅重试写盘。临时音轨、预览、诊断和任务队列不作为文稿持久化。

## 模型、组件与诊断

- [catalog.json](../scribe/catalog.json) 记录权重和组件的版本、精度、地址、大小、SHA-256、抽取文件和长度预算。model.py 动态添加 sense，按 Python 小版本匹配 ONNX CUDA 组件，3.14 使用 ort314。保留 ort310、ort311 清单以识别旧版资源。旧版标准 0.6B 目录、用户明确关联目录、环境变量入口继续有效。自动模式优先外部指定。若在多个 Python 环境间切换，分别安装匹配 ABI 的 ONNX CUDA 组件。
- q06、q17 是 Qwen3-ASR ONNX，CPU 用随包 sherpa-onnx，CUDA 另用匹配的 ORT 组件和本地 DLL。g06、g17 是 GGUF Q8_0，通过 transcribe.cpp，CPU 和 Vulkan 共用 vk，CUDA 使用 cu。GGUF 的 CUDA 回退仍需要 vk。sense 为 CPU 自备目录，含 model.int8.onnx、tokens.txt，不支持术语。
- 使用 model.expected / verify 核对安装内容。下载先确认，再通过 assets.manage、worker 的 assets 模式暂存、校验、解压和独立进程自检。模型用自建样音，组件分别探测后端或加载 DLL。通过后逐项 activate，保留 previous。外部关联只检查必需文件与加载效果，不等同按发布清单校验全部哈希。仅关联可信目录。版本资料变化时同步清单、引擎参数、DLL、依赖、许可、样例与复测结果。
- engines 负责解码适配、预算及异常分类。devices 探测驱动、设备标识与进程 PDH 活动。自动模式依据模型、运行库文件指纹与驱动重新确认。本机对照为一轮首次解码和三轮稳定耗时。两侧输出相同、重复稳定、含 API、GPU 计算可确认，且稳定耗时比大于 1.05，才标记可加速。这是短样门槛，无法证明长片收益。
- 自检、正式识别和盲测共用推理锁。自动 GPU 的 DeviceFailure 最多触发一次同权重 CPU 重试，不重新取音频。指定设备和未知错误直接交由用户处理。厂商诊断、显存占用、组件加载均不能替代 A13 实测。
- model.data_directory 按代码位置定位源码根目录或便携启动器目录下的 data。settings.json 保存设置，folder.txt 保存手动选择的归档路径。缺省归档、模型、组件和工作区分别为 data/文稿、data/models、data/components、data/work。主进程与 worker 使用相同规则，默认位置不写死在 defaults 中。
- 桌面入口 initialize_data 检查默认位置是否被重定向。仅在目标配置文件缺失时从旧版 `%LOCALAPPDATA%\VideoScribe` 只读导入，旧版默认资源目录改用新位置，已登记路径保留为外部关联，旧模型、旧文稿和旧配置不移动。开发版与新发行版按各自根目录隔离。安装及运行时数据不在打包白名单内。

## 外部模型与后续多模型协作

- library 管理模型列表、链接检查和按需显示的组件。local_model 对用户选择的一个目录逐一检查必要文件及路径范围，多个匹配或没有完整匹配时拒绝。外部目录只读关联，自检失败不切换，解除关联不删原件。
- 内置链接只匹配 catalog 的模型地址。其他链接仅允许 Hugging Face 公开仓库根目录的 Qwen3-ASR 0.6B 或 1.7B Q8_0 GGUF。worker 的 weight_info 先读元数据，把 main 固定成提交版本，校验文件名、长度上限和 LFS SHA-256。只从指定域下载单个权重，拒绝凭据和任意路径。名称、摘要和加载自检不能证明发布者可信，需用户确认来源与许可。第三方权重的来源、长度和摘要按实际目录保存在本地 downloads，供后续迁移、版本显示和卸载复核。加速库始终走内置清单。
- 目前每种规格启用一个版本，支持原版本回滚。双模型比较使用同一音频，串行运行并分别释放内存，结果只用于用户比较。正式转写只使用一份完整结果。
- 后续先将引擎能力与具体权重分离，以引擎、格式、版本和摘要标识实例，记录语言、设备、内存预算、术语能力与许可。扩展新模型先补文件检查、解码适配、内置样本和失败测试，不执行仓库脚本。
- 多模型联动优先做可选的本地复核。可用字幕仍直接提交。确需转写时保留相同的 PCM、来源身份及分段范围，主模型结束并释放后再让第二模型检查用户指定的疑点。逐段展示差异，保留原始结果，禁止自动补字、拼接或覆盖。只有完整且来源一致的单份结果可按原规则提交。取消、资源不足或结果冲突时保留明确状态，清理临时音频。该流程尚未实现，需用 A03～A06、A09、A12、A13 复测。

## 界面与偏好

- theme 在 Tk 主线程管理配色和 ttk 样式。跟随系统时读取 Windows 当前用户的 AppsUseLightTheme，约每 2.5 秒复核，读取失败采用浅色。窗口映射和主题切换时通过 GetAncestor 找到原生窗口，设置 DWM 深色属性并用 WM_NCACTIVATE 刷新标题栏。Windows 11 另设边框、标题与文字颜色。文件选择和确认框仍由系统控制。
- ui 只读取 theme、fold。旧的尺寸、密度、最大化、行距和字号在加载时忽略，下次保存外观时清除。启动窗口取屏幕限制和缩放后的最小尺寸。widgets 给标签、表格和只读结果提供复制菜单，输入框保留编辑菜单。模型页与链接检查、校验详情都在同一个内容区切换。
- 测试进程启动前清除 VIDEOSCRIBE_MODEL，将 LOCALAPPDATA 和 VIDEOSCRIBE_DATA_DIR 设为独立临时绝对路径，后者会禁用旧配置和旧模型发现。自检入口自行设置隔离目录。test_appearance.py 使用自建任务和屏幕外 Tk 窗口检查真实布局及点击，不能替代不同物理屏幕的验收。
- 构建使用全新的独立运行时，禁止把旧版 .lab/rc1-runtime 或开发用虚拟环境作为发布输入。

## 在新机继续开发

在源码根目录打开 PowerShell。安装 64 位 Python 3.14（带 Tk 和 pip）。启动脚本会尝试 Python Launcher 和 PATH，已有 .venv 的版本不匹配时停止，勿覆盖其他环境。首次安装及修复时从 PyPI 安装锁定的二进制包。启动自检使用隔离数据，退出码 0 表示通过。没有 py 命令时，将第一条的 py -3.14 换成已确认版本的 python。

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-win314.lock
.\.venv\Scripts\python.exe -B -m pip check
.\runtime.cmd check
.\.venv\Scripts\pythonw.exe -E -s -B -X utf8 start.pyw
```

requirements.txt 固定开发直接依赖，yt-dlp 的 default 额外依赖包含其脚本组件。开发只需本机环境。tools/make_shortcut.ps1 是可选本地快捷方式生成器，会重绘图标，日常不需要执行。不要携带生成的 .lnk。

## 构建、校验与回退

在源码根目录运行离线测试。临时环境变量仅作用于测试子进程。

```powershell
@'
import os, pathlib, subprocess, sys, tempfile
with tempfile.TemporaryDirectory() as d:
    env = dict(os.environ, LOCALAPPDATA=d, VIDEOSCRIBE_DATA_DIR=str(pathlib.Path(d).resolve() / "data"))
    env.pop("VIDEOSCRIBE_MODEL", None)
    sys.exit(subprocess.call([sys.executable, "-E", "-s", "-B", "-X", "utf8", "-m",
                              "unittest", "discover", "-s", "tests", "-v"], env=env))
'@ | .\.venv\Scripts\python.exe -B -
```

在全新源码目录用 PowerShell 运行。第一条仅在没有 .lab/python 时执行，需要联网、tar.exe、允许执行本地脚本的环境。脚本使用固定 URL 和摘要的 CPython 3.14.11 Windows x64 独立发行版，按 requirements-win314.lock 装二进制包。编译需要系统目录下 .NET Framework 4.x x64 的 csc.exe。勿将系统 Python 或虚拟环境传给发行构建。

```powershell
.\tools\prepare.ps1
.\.lab\python\python.exe -B -m pip check
.\.lab\python\python.exe -B -X utf8 -m unittest discover -s tests -q
.\.lab\python\python.exe -B -X utf8 tools/package.py --zip
.\.lab\python\python.exe -B -X utf8 tools/source.py
Get-FileHash -Algorithm SHA256 .\dist\*.zip
$p = Start-Process -FilePath .\dist\VideoScribe-Release\VideoScribe.exe -ArgumentList '--self-test' -WindowStyle Hidden -Wait -PassThru
$p.ExitCode
```

- 输出已存在时拒绝覆盖。重建时分别使用 `--out dist/Release-next` 和 `--out dist/Source-next.zip`。源码脚本可独立用开发 Python 执行。新增模块、非代码资源或测试脚本时同时检查两份打包清单。发布前检查源码模块目录和干净运行时中无无关文件。不要从用户正在使用的程序目录拼包。
- 对照 .sha256 文件，在另一新目录解压 ZIP 后再次运行其中 EXE 的 `--self-test`，退出码 0 表示本机隐藏窗口离线自检通过。核验用户实际启动、路径移动及干净 Windows 的方法见 [验收记录](VALIDATION.md)。保留上个可用包，关闭新版本再从旧目录启动。不要覆盖用户模型或文稿。
- 组件来源见 [独立 Python](https://github.com/astral-sh/python-build-standalone)、[yt-dlp](https://github.com/yt-dlp/yt-dlp)、[FFmpeg](https://ffmpeg.org/)、[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)、[transcribe.cpp](https://github.com/handy-computer/transcribe.cpp)、[Qwen3-ASR](https://github.com/QwenLM/Qwen3-ASR) 和清单内固定地址。保留随包许可，公开再分发前复核许可、签名和第三方材料。
