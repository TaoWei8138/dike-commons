# Dike Commons

[English](README.md) · [参与提案](CONTRIBUTING.md) · [机制说明（英文）](MECHANISM.md) · [MIT 许可证](LICENSE)

**Dike Commons 的目标是让大模型在社区共同制定的规则下驱动慈善分配。**

受助者、捐赠者、代办人、配送人员和独立观察者可以共同提出、检验和修订规则。现在可以让模型直接读求助自述、走访和签收记录，决定是否需要补证、这户应批几份、什么时候需要。评审前无需管理员给家庭打困难分。程序检查决定的依据和数量边界，再按库存、捐赠和预算模拟配送。

**[下载 v0.2.0](https://github.com/TaoWei8138/dike-commons/releases/tag/v0.2.0)** · 要体验互助小镇和多账号应用，请下载完整源码包。文件名包含 `demo` 的压缩包只提供离线规则对比。

## 打开多账号应用

请只使用虚构资料。本机试用版不核验真实身份，不收款，不配送。首次安装请在源码目录使用 Python 3.12。

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install ".[portal]"
python -m dike.portal
```

保持终端开启，打开 [Dike Commons](http://127.0.0.1:8765/)。macOS 安装后可双击 **Start Dike.command** 再次启动。Windows PowerShell 请把激活环境的命令换成 `.venv\Scripts\Activate.ps1`。

- [**运行一个慈善组织**](http://127.0.0.1:8765/live)。进入即从三份待审申请和空仓库开始。默认每 6 秒一轮，每 16 轮换月。你可以停止新增模拟捐赠，自己捐赠或申请，点最新流水追查分配，再到社区议事提出新规则。虚构家庭会自动签收，你提交的申请需要自己签收。后台在本机服务运行且会话有效时持续推进，六个模拟月后降至每五分钟一轮，可随时恢复加速。会话有效期为 12 小时，退出体验会清除该空间。
- **免注册体验四种身份**。先以申请人申报食品包，切换到捐赠人捐出食品包，再回到申请人确认签收。捐赠人的消息里会收到回执。点“进入下月”可测试连续资助。退出体验后这个独立空间会关闭。
- **注册账号**。每个账号选择一个角色，加入同一个本机组织。要同时登录，可以用不同浏览器或浏览器个人资料。注册区按自然月推进。重启后记录保存在 `runs/portal/commons.sqlite3`，其中申请正文可读，请妥善保管。
- **代办人**填写申请并私下交付交接码。本人可以确认或拒绝。没有网络时，**社区见证人**可当面回读，记录授权，再将私人查询码交给本人。代办人不能代为授权或签收。
- **社区议事**允许各角色提案、讨论和投票。当前可调整新急户首份优先比例与备款上限。至少三个角色组加入后可以投票，通过对照试行和第二次表决的规则只影响后续分配。

### 在互助小镇跟随一户家庭

[互助小镇](http://localhost:8765/live)用小人演示当前模拟账本的近期流水。点红帽捐赠人可以捐赠，点评审机器人查看申请，点绿帽配送员核对分配顺序。选择一户家庭可跟随后续进展，用左右箭头逐笔回看，点“回到实时”恢复全部动态。重播动作不会重复记账。公共仓的数字始终显示当前可用库存。

### 管理后台如何追查分配依据

打开[案例演练](http://127.0.0.1:8765/manage/cases)，查看 14 份虚构申请与三个月的物资流转。ChatGPT 为这些材料逐案作出 17 次判断，其中有 3 次复核。切换步骤会沿用对应的评审决定，重新运行分配引擎。案例演练不调用外部服务。

[第 12 步](http://127.0.0.1:8765/manage/cases?step=12&view=rounds#workbench)有两份食品、四户候选。可以核对首份优先、同序抽签和每个包裹的去向。在“试改规则或捐赠”中，可以在某步开始前更改新急户优先比例，或在该步结束后追加捐赠。系统列出每户增减数量，不会改动成员账目或社区表决。

要查看注册账号的实际操作，请用独立浏览器打开[本机组织后台](http://127.0.0.1:8765/manage)。首次启动时会在数据库旁生成专用管理访问码，默认保存在 `runs/portal/commons.manager-access.txt`。请勿分享该文件。管理者可以查看本人授权后的材料、历次决定、当时的候选顺序、备款、退回和签收，不能改判或投票。未授权的代办草稿与交接码不会展示。四角色体验也有独立的“分配后台”。早期数据可能没有当时的排序记录。

### 为新申请启用大模型评审

默认演练按申请数量和期限模拟核准，不判断自述真伪。要为注册区启用模型，请先[配置模型服务](#让模型决定当天怎么分)，停止本机服务，再运行 `python -m dike.portal --llm llm.local.toml`。经确认后，虚构申请自述和需求会发往配置的外部服务。模型可以要求补充说明、给予临时帮助或决定核准数量和期限。实际分配还受库存和社区规则约束。每次评审使用一次请求，可能计费。额度用完会保留待审申请，无效答复不会自动核准。

加上 `--live-reviews` 可同时为自动运行空间中参与者新提交并授权的申请启用模型。暂停期间不会发起新的评审，已发出的请求仍可能返回。系统生成的家庭始终复用 ChatGPT 对相同案例的预审，不消耗调用额度。

另有[大模型盲评与线下代办实验](#从一份申请开始盲评)、[按月续助与断捐实验](#怎样让救助接续下去)和[大模型派单实验](#让模型决定当天怎么分)。静态演示保留了 v0.1.0 的规则基线。

## 先体验规则基线

一家人先申请了冬衣，又申请了食品。仓库里只有食品。如果他们愿意，能不能先送食品？

下载并解压源码包，双击 [docs/zh/index.html](docs/zh/index.html)。如果用的是演示包，直接打开 `zh/index.html`。GitHub 的文件页面显示源码，解压后可离线交互。

1. 在寒潮情景下，比较“按清单顺序发放”和“经家庭同意，先发清单上其他缺少的物品”。
2. 选中办结情况，点开方格查看同一批家庭在两种规则下的结果。试着找一个与平均趋势相反的样本。
3. 回放第一组的 30 天，追踪一笔捐赠或一户家庭。在首页写下建议，复制到 GitHub Issue。网页不会替你发送。

### 寒潮下，谁受益，谁还在等？

每组使用相同的申请、常规捐赠和市场报价。下表为 100 组配对模拟的平均值。

| 30 天的结果 | 按序发放 | 灵活发放 |
| --- | ---: | ---: |
| 至少收到一份物资的家庭 | 51.21 | 61.10 |
| 已收到全部所需物资的个案 | 41.61 | 36.42 |
| 实际送达份数 | 115.38 | 124.25 |
| 过期份数 | 34.54 | 23.94 |

灵活发放在 100 组里都覆盖了更多家庭，但有 93 组办结的个案更少。种子 `20261255` 是个反例，两项指标同时提高。**怎么帮助那些只差最后一份物资、却一直在等的家庭？** 可以先给出一个反例或一条规则，不需要写代码。

## 运行 Python 引擎

建议使用 Python 3.12。在含有 `pyproject.toml` 的源码目录运行以下命令。Windows PowerShell 请把第二行换成 `.venv\Scripts\Activate.ps1`。

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install .
python -m dike --scenario winter --out runs/first
```

首次安装需要 Python 依赖。之后可在本地离线运行。打开 `runs/first/index.html` 查看本次生成的英文回放。不带 `--out` 时，终端直接显示每日流水。

```sh
# 在现金断供期，第 8 天追加 330 个模拟资金单位，第 9 天追加 6 份食品
python -m dike --scenario gap --add 8 Cash 330 --add 9 Food 6

# 固定紧急、等待、困难、抽签权重，并允许灵活发放
python -m dike --scenario flood --weights 20 60 20 0 --flexible

# 用相同的输入比较两套优先规则
python -m examples.compare_rules
python -m dike --help
```

## 从一份申请开始盲评

使用现有的 `llm.local.toml` 或按[派单实验](#让模型决定当天怎么分)配置。请勿把密钥写进命令或提交到仓库。

```sh
python -m dike.review prepare runs/review --cases 36 --pairs 18 --intake-days 6 --days 14
python -m dike.review run runs/review --llm llm.local.toml --supply-trials 100
```

模型只收到本批自述和当期证据。每批默认 6 份，模板限制每次启动只调用一次，服务商可能计费。**重复运行第二条命令可从下一批继续**。初审完成后，换编号、改措辞复测，再为减量、暂缓、未批和部分全批申请补充回访。决定锁定后才计算误批、漏批和实际送达。100 组只重抽捐赠与报价，无需再次调用模型。

也可离线把 `packet.json` 交给评审者，按其中格式存好答复，执行 `python -m dike.review submit runs/review answers.json`，直到完成。只给评审者看当前材料，保留 `sealed.json` 和 `progress.json` 在本机。之后运行 `python -m dike.review status runs/review --supply-trials 100` 可重算报告。打开 `runs/review/index.html` 看逐户判断、措辞复测和逐日账本。

## 没有网络时，谁可以帮我申请？

```sh
# 无需密钥，独立比较两种身份的信用机制
python -m dike.agency_trial --out runs/agency
# 已完成盲评时，还可对比线下代办、上门时间与当晚救助
python -m dike.agency_trial --review runs/review --out runs/agency-access
```

打开对应目录下的 `index.html`，切换不同抽查名额。申请人只对本人确认的陈述负责，代办人只对授权和转述负责。核实后的善意纠错与如实转述获得同等感谢。缺材料、暂时联系不上或申请没获批，都不会损害信用。记录只影响后续核查和私下认可，不能换受助顺位。详见[双角色信用与代办规则](ASSISTED_REVIEW.zh-CN.md)。

## 怎样让救助接续下去？

家庭预计需要三个月帮助，领了一个月就主动暂停。等他们再次需要时，恰好原捐赠人停捐。怎样鼓励及时减量，又让新来的急需者还有机会？[连续资助机制](CONTINUITY.zh-CN.md)把资格、已备款的承诺和捐赠接续分开处理。

```sh
python -m dike.support prepare runs/families
python -m dike.support run runs/families --llm llm.local.toml
# 重复第二条命令直到按月评审结束，再离线重放
python -m dike.support compare runs/families --out runs/support --trials 100
```

每批只交给模型当月材料，模板每次启动最多请求一次，服务商可能计费。离线评审只给评审者看当期 `packet.json`，用 `python -m dike.support submit runs/families response.json` 逐批提交。用 `status` 重新生成下一批材料。保管好种子和提交记录，等所有评审结束再揭晓真实缺口。

打开 `runs/support/index.html` 查看中文回放，或 `runs/support/english.html` 查看英文版。用不同目录和种子重复上述流程，第二批家庭用于复验候选规则，第三批用于逐月移动断捐时点，并测试主动暂停后的复助顺位。

```sh
python -m dike.support compare runs/families --validation runs/second --outage-test runs/third --out runs/comparison
```

在“社区改规则”里比较方案，导出 JSON 草案。用 `--rulebook draft.json` 和新的输出目录重新试验。页面不会代替社区投票，也不接受真实捐款。

## 让模型决定当天怎么分

从这份源码安装后，若还没有本地配置，把 [llm.example.toml](llm.example.toml) 复制为 `llm.local.toml`。填写支持 Chat Completions 的服务地址 `base_url`、模型名 `model` 和 `api_key`。程序会向配置的 HTTPS 服务发送模拟数据，并在请求头中使用密钥。请只在本机保存此配置。

```sh
python -m dike --llm llm.local.toml --scenario winter --days 2 --weights 100 0 0 0 --out runs/llm-first
```

这个例子里，第 1 天缺少配送经费，第 2 天模型选择家庭和物资的具体配对。全部分数来自紧急程度，模型可以在同分家庭间参考等待时长作选择。选中市场报价就会触发模拟采购。引擎校验资格、距离、有效期、预算、优先分、派单量和紧急覆盖，方案被拒时整天沿用规则方案。

打开 `runs/llm-first/index.html` 看每日理由和改派明细，在 **Compare rules** 查看两条路径的结果。目录里还有独立规则对照 `baseline.json`、模型路径 `winter.json` 和 `comparison.csv`。采纳方案和实际改派分别统计。相同种子可以复现外部事件，模型的回答可能变化。

模板默认每次运行最多请求一次，服务商可能计费。想连续模拟时可调高 `max_calls`，去掉 `--weights` 即可恢复模拟议事。试行和生效观察期由规则执行，其余有可行派单的日子最多请求一次。默认替换家庭不能损失优先分，可用 `--priority-gap 5` 试验每对替换最多降低 5 分的效果。该限制是本次实验的设置。详见[分配权限说明](MECHANISM.md#model-allocation)。

## 复现公开结果

```sh
python -m dike --scenario all --days 30 --seed 20261226 --trials 100 --out runs/repro
python -m unittest discover -s tests -v
```

请用新目录或空目录。全量模拟需要几分钟，覆盖日常困难（`community`）、洪灾（`flood`）、寒潮（`winter`）、现金断供（`gap`）。每种情景使用 20261226 到 20261325 的连续整数种子。每份 CSV 有 400 组配对结果，可与[发放顺序对照](docs/pairs.csv)及[等报价捐赠对照](docs/gifts.csv)核对。每种情景的 JSON 包含首个种子的逐日记录、单项变化对照及跨种子统计。

## 首版边界

首版模拟提案、分组表决、试行、再确认和恢复旧规则。成员和选票由脚本生成。指定 `--weights` 后全程固定权重。静态回放仅供查看和起草建议。要实际投票和登记模拟物资，请使用上面的多账号应用。

所有个案、资金和物资都是虚构的。模拟不能证明存在唯一公平规则或博弈最优解，也不能用于决定真实个人应否得到救助。**请勿提交真实个人信息或求助资料。**
