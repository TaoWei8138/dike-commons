# Dike Commons

[English](README.md) · [参与提案](CONTRIBUTING.md) · [机制说明（英文）](MECHANISM.md) · [MIT 许可证](LICENSE)

**Dike Commons 的目标是让大模型在社区共同制定的规则下驱动慈善分配。**

受助者、捐赠者、配送人员和独立观察者可以共同提出、检验和修订规则。大模型根据已核验的需求、库存、捐赠和预算，给出具体方案，说明物资给谁、给多少、何时发放。执行前由程序按已采纳的规则和资源限制校验。

**Beta 进度。** 公开版 v0.1.0 提供规则分配基线，使用模拟数据和脚本选票。下一步是接入大模型生成分配方案。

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

## 复现公开结果

```sh
python -m dike --scenario all --days 30 --seed 20261226 --trials 100 --out runs/repro
python -m unittest discover -s tests -v
```

请用新目录或空目录。全量模拟需要几分钟，覆盖日常困难（`community`）、洪灾（`flood`）、寒潮（`winter`）、现金断供（`gap`）。每种情景使用 20261226 到 20261325 的连续整数种子。每份 CSV 有 400 组配对结果，可与[发放顺序对照](docs/pairs.csv)及[等报价捐赠对照](docs/gifts.csv)核对。每种情景的 JSON 包含首个种子的逐日记录、单项变化对照及跨种子统计。

## 首版边界

首版模拟提案、分组表决、试行、再确认和恢复旧规则。成员和选票由脚本生成。指定 `--weights` 后全程固定权重。网页仅供查看和起草建议，不接收真实投票或捐赠。

所有个案、资金和物资都是虚构的。模拟不能证明存在唯一公平规则或博弈最优解，也不能用于决定真实个人应否得到救助。**请勿提交真实个人信息或求助资料。**
