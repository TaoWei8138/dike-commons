# Help shape the next rule

You can write in any language. A counterexample, an accessibility problem or an account of **a fictional household** is enough to start. Never include a real person's name, address, financial records or medical details. This repository cannot handle aid requests.

## Propose a change without writing code

Open the offline demo. Pick a scenario and a pair of runs. Use **Propose a rule** to create a Markdown draft, then paste it into a GitHub issue using the [rule template](.github/ISSUE_TEMPLATE/rule-proposal.md). Include a condition that would make you withdraw the proposal.

For example, allow a family to opt into a different item after two days of waiting. Check whether this leaves households with one missing item waiting longer. A reviewer could challenge the waiting threshold, provide a seed where it fails or propose a revision. Link follow-ups to the original issue.

## Contribute an experiment or a fix

1. Follow the [installation steps](README.md#run-a-simulation). For development, use `python -m pip install -e .`.
2. Start from [a paired comparison](examples/compare_rules.py). Record scenario, seed, duration, changes and outcomes. Include at least one measure that might worsen.
3. Add a regression test and run `python -m unittest discover -s tests -v`. Explain any changes to the baseline or constraints.
4. In a pull request, link the issue and describe the evidence and remaining uncertainty. Keep local outputs, credentials and personal data out of your changes.

GitHub proposals are public discussion. Simulated council ballots are separate. We welcome translations and corrections to the English and Chinese explanations.

## 中文参与指南

欢迎用任何语言参与。可以从一个虚构家庭、一个反例或一个页面使用障碍开始。请勿上传真实姓名、住址、病历、财务或求助资料。

在离线演示中选择情景和样本，用首页的提案功能生成草稿，自行复制到 GitHub Issue。说明适用条件、谁可能等待更久、怎样衡量、什么情况下应停止试行。可以引用已有提案，补充反例或提出修订。讨论不会直接改变引擎规则。

贡献代码时请记录种子、天数、规则差异和可能变差的指标。补充回归测试并运行 `python -m unittest discover -s tests -v`。请勿提交本地运行产物、密钥或个人数据。
