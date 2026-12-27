# Release history

## 0.2.0

Run a local aid community with optional LLM reviews under rules participants can change. Try stopping new donations, contributing a parcel yourself and following it to a household.

- Watch the animated village handle applications, donations, allocations and receipts. Follow one household or inspect the queue behind a decision.
- Apply, assist a neighbor, witness consent or donate through separate accounts. Propose changes, compare their effects and vote.
- Explore 14 fictional cases with 17 recorded ChatGPT decisions. Experiment with assisted applications, renewals, interrupted gifts and constrained model dispatch.

### Try the village

Extract **Dike-Commons-v0.2.0.zip**. From the extracted project directory, run these commands in a Python 3.12 virtual environment.

```sh
python -m pip install ".[portal]"
python -m dike.portal
```

Open `http://127.0.0.1:8765/live` and enter the organization. The **demo** ZIP contains only the offline comparison. For a wheel install, use `python -m pip install "./dike_commons-0.2.0-py3-none-any.whl[portal]"` in place of the first command. Checksums are in `SHA256SUMS.txt`.

**Simulation only.** Use fictional data. No payments or shipments occur. The default mode reuses prior reviews for generated households and simulates approval for new filings. Live model calls require a configured provider and consent, and may incur charges. See the [English guide](https://github.com/TaoWei8138/dike-commons/blob/v0.2.0/README.md).

### 中文说明

本版加入互助小镇、多角色申报、连续捐赠、签收追踪与社区表决。请下载 **Dike-Commons-v0.2.0.zip**，按[中文指南](https://github.com/TaoWei8138/dike-commons/blob/v0.2.0/README.zh-CN.md)安装。带 `demo` 的压缩包仅用于离线规则对比。

仅限虚构案例，不发生真实付款或配送。系统家庭复用已有的 ChatGPT 评审，新申请默认按填报量演练。实时大模型评审需单独配置和授权，调用可能产生费用。

## 0.1.0

First standalone research release of Dike Commons.

- English and Simplified Chinese offline comparisons and a 30-day replay for each of four synthetic scenarios.
- A Python engine for continuous requests, cash and in-kind donations, procurement, allocation, audits and reconciliation.
- A council model with group votes, paired trials, confirmation and restoration.
- Paired data for delivery order and equal-quote donations, a runnable example and an issue template.

The offline demo accepts no donations, stores no shared ballots and connects to no blockchain.
