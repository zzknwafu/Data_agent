# 归因分析 Agent 项目说明

## 项目目标

这个项目的目标，是把一个数据分析师做归因分析时的核心工作流程结构化、代码化，并逐步演化成一个可复用的分析 Agent。

当前版本聚焦一个具体问题：

- 输入一份 CSV 原始数据
- 识别哪一天出现 CR 异动
- 定位异常集中在哪个城市、哪个公司或分组
- 继续下钻到时段、距离桶、漏斗环节
- 输出给不同业务角色可直接使用的归因报告

这个项目不是简单“让大模型读表格”，而是分成了几层：

- 用确定性代码做数据聚合和归因
- 用 Agent 模式模拟分析师的思考和取证过程
- 用报告层把同一份证据翻译成不同业务方能理解的话

## 当前目录结构

- [run_cr_attribution.py](/Users/zhangzhaokai/Documents/Data_agent/run_cr_attribution.py): 统一运行入口
- [src/attribution_agent/model_access.py](/Users/zhangzhaokai/Documents/Data_agent/src/attribution_agent/model_access.py): 模型接入层
- [src/attribution_agent/agent_patterns.py](/Users/zhangzhaokai/Documents/Data_agent/src/attribution_agent/agent_patterns.py): Agent 设计模式层
- [src/attribution_agent/csv_analysis.py](/Users/zhangzhaokai/Documents/Data_agent/src/attribution_agent/csv_analysis.py): 结构化数据分析与归因底座
- [src/attribution_agent/cr_attribution_agent.py](/Users/zhangzhaokai/Documents/Data_agent/src/attribution_agent/cr_attribution_agent.py): 面向 CR 归因场景的组合 Agent
- [src/attribution_agent/business_reporting.py](/Users/zhangzhaokai/Documents/Data_agent/src/attribution_agent/business_reporting.py): 面向业务方的报告输出层

## 整体体系

可以把整个系统理解成 4 层。

### 1. 模型接入层

文件：

- [src/attribution_agent/model_access.py](/Users/zhangzhaokai/Documents/Data_agent/src/attribution_agent/model_access.py)

作用：

- 统一接 OpenAI 兼容格式模型
- 屏蔽不同模型服务地址、API Key、模型名的差异
- 提供同步、异步、JSON 输出、流式输出能力

适合理解为：

- “怎么调用模型”

这层不懂业务，也不懂归因，只负责把模型调用变成一个稳定接口。

## 2. Agent 设计模式层

文件：

- [src/attribution_agent/agent_patterns.py](/Users/zhangzhaokai/Documents/Data_agent/src/attribution_agent/agent_patterns.py)

作用：

- 抽象 Agent 的基本运行接口
- 实现两种常见分析型 Agent 模式

包含两种模式：

- `ReAct`
  - 模拟“边看边想边行动”
  - 典型流程是：判断下一步要看什么 -> 调一个工具 -> 拿到观察结果 -> 再决定下一步
  - 适合做逐步下钻和证据收集
- `Plan-and-Solve`
  - 模拟“先规划，再逐步执行”
  - 先拆成若干分析步骤，再逐个求解，最后汇总结论
  - 适合做全局分析框架和步骤安排

适合理解为：

- “分析师怎么思考和组织分析过程”

## 3. 归因分析底座

文件：

- [src/attribution_agent/csv_analysis.py](/Users/zhangzhaokai/Documents/Data_agent/src/attribution_agent/csv_analysis.py)

这是当前项目里最核心、最可靠的一层。

作用：

- 读取 CSV
- 汇总每天整体 CR
- 先判断整体和城市级异常是否达到深挖阈值
- 找出异常城市
- 找出异常公司
- 比较 `migrated / non_migrated`
- 下钻到时段和距离桶
- 拆解 CR 跌幅来自哪个漏斗环节
- 输出两层归因表达，便于业务理解

这层完全不依赖大模型，属于确定性分析逻辑。

当前已经内置的漏斗链路包括：

- `demand_orders`
- `broadcasted_orders`
- `after_broad_orders`
- `after_pcaa_orders`
- `after_dcaa_orders`
- `completed_orders`

并把它们映射成了几个阶段：

- `br`: 广播成功率
- `after_broad`: 广播后留存率
- `after_pcaa`: 接驾前留存率
- `after_dcaa`: 派前留存率
- `leaf`: 完单叶子节点留存率

同时，这一层现在额外包含两类能力：

- `trigger`
  - 先判断整体或城市级指标是否达到需要深挖的阈值
  - 避免把正常波动直接解释成“根因”
- `layered attribution`
  - 一级归因：`BR / CBA_after_broad / AR`
  - 二级归因：`PCAA / DCAA / CR`
  - 更适合向业务方解释“到底是哪一层先出问题”

适合理解为：

- “真正做数据分析和归因计算的引擎”

## 4. 场景 Agent 与业务报告层

文件：

- [src/attribution_agent/cr_attribution_agent.py](/Users/zhangzhaokai/Documents/Data_agent/src/attribution_agent/cr_attribution_agent.py)
- [src/attribution_agent/business_reporting.py](/Users/zhangzhaokai/Documents/Data_agent/src/attribution_agent/business_reporting.py)

### CRAttributionAgent 做什么

`CRAttributionAgent` 是一个组合型 Agent。

它不是自己分析数据，而是把前面的能力组织起来：

- 先用 `csv_analysis` 产出结构化证据
- 再用 `Plan-and-Solve` 规划分析步骤
- 再用 `ReAct` 调数据工具逐步取证
- 最后汇总成自然语言结论

适合理解为：

- “一个会调用分析底座的智能分析师”

### BusinessAttributionReporter 做什么

同一份归因证据，不同业务方并不需要同一种表达方式。

比如：

- 算法更关心阶段指标、策略退化、参数和实验
- 运营更关心城市、公司、供给、履约和现场动作
- 产品更关心迁移链路、配置差异、灰度和回滚

所以报告层做两件事：

- 自动判断这次问题需要哪些角色介入
- 面向不同角色输出不同语言风格的报告

当前会自动识别并排序：

- `运营`
- `算法`
- `产品`

如果将来场景扩大，也可以继续增加：

- 销售
- 客服
- 风控
- 商家运营

## 三种运行模式

入口文件：

- [run_cr_attribution.py](/Users/zhangzhaokai/Documents/Data_agent/run_cr_attribution.py)

当前有三种模式。

### 1. `evidence`

作用：

- 只跑确定性分析逻辑
- 不调用模型
- 输出结构化证据

特点：

- 稳定
- 可复现
- 适合做日报、监控、批处理、生产默认链路

适合数据分析师的理解：

- “先把事实跑出来”

### 2. `report`

作用：

- 先跑 `evidence`
- 再自动生成适合不同业务方的报告

特点：

- 不依赖模型
- 直接给出业务可读结果
- 很适合对外同步、邮件、日报、复盘材料

适合数据分析师的理解：

- “把事实翻译成业务能直接消费的话”

### 3. `agent`

作用：

- 调用模型
- 用 `Plan-and-Solve + ReAct` 组织分析过程
- 生成更像人类分析师的分析路径和结论

特点：

- 更灵活
- 更像“会思考的分析助手”
- 能处理更开放的问题和更自然的表达

限制：

- 需要安装 `openai` SDK
- 需要配置模型环境变量

适合数据分析师的理解：

- “在确定性证据之上，再加一个会思考、会组织表达的智能层”

## 推荐理解顺序

如果你是数据分析师，建议按下面顺序理解这个项目。

1. 先看 [src/attribution_agent/csv_analysis.py](/Users/zhangzhaokai/Documents/Data_agent/src/attribution_agent/csv_analysis.py)
   重点理解：这个项目是怎么从原始订单漏斗数据，聚合成城市、公司、时段、距离桶和阶段贡献的。
2. 再看 [src/attribution_agent/business_reporting.py](/Users/zhangzhaokai/Documents/Data_agent/src/attribution_agent/business_reporting.py)
   重点理解：同一份证据，怎么翻译给不同角色。
3. 再看 [src/attribution_agent/agent_patterns.py](/Users/zhangzhaokai/Documents/Data_agent/src/attribution_agent/agent_patterns.py)
   重点理解：如果以后让模型参与分析，分析流程会如何被组织。
4. 最后看 [src/attribution_agent/cr_attribution_agent.py](/Users/zhangzhaokai/Documents/Data_agent/src/attribution_agent/cr_attribution_agent.py)
   重点理解：这些模块是怎么被拼成一个完整 Agent 的。

## 当前数据分析流程

当前这套 CR 归因流程，基本等价于一个分析师会做的事情：

1. 看整体每日 CR，确认是否真的有异常日
2. 用 trigger 先判断整体或城市级是否达到深挖阈值
3. 看城市拆分，找到异常集中在哪个城市
4. 看公司/商户拆分，找到具体异常对象
5. 看迁移组和非迁移组，判断是不是链路差异
6. 看时段和距离桶，找到最明显的业务场景
7. 做漏斗阶段贡献分解，确认问题首先出在哪个环节
8. 用一级/二级归因表达把结果讲清楚
9. 组织成不同业务方能理解、能行动的报告

这就是这个项目最重要的设计思想：

- 先拿事实
- 再做归因
- 最后做翻译和推动协同

## 当前这份样例数据的结论

基于 [simulated_metrics_2025-03-18.csv](/Users/zhangzhaokai/Documents/Data_agent/simulated_metrics_2025-03-18.csv)，当前系统已经能稳定识别：

- 异常日：`2025-03-18`
- 异常城市：`深圳`
- 重点异常对象：一批 `深圳 migrated` 公司，代表公司如 `深圳-M04`
- 重点场景：`晚高峰`、`6km+`
- 主导环节：`广播成功率`

这意味着当前分析引擎已经具备了：

- 全局定位异常
- 分层拆解问题
- 找主导环节
- 输出跨角色报告

## 如何运行

### 1. 输出结构化证据

```bash
python3 run_cr_attribution.py --csv simulated_metrics_2025-03-18.csv --mode evidence
```

### 2. 输出业务报告

```bash
python3 run_cr_attribution.py --csv simulated_metrics_2025-03-18.csv --mode report
```

### 3. 运行完整 Agent

先准备环境变量：

```bash
export OPENAI_API_KEY="your-key"
export OPENAI_BASE_URL="your-openai-compatible-endpoint"
export OPENAI_MODEL="gpt-4o-mini"
```

如果本地还没安装 SDK：

```bash
pip install openai
```

然后执行：

```bash
python3 run_cr_attribution.py --csv simulated_metrics_2025-03-18.csv --mode agent
```

## 为什么要同时保留 `evidence` 和 `agent`

这是整个项目里一个很重要的设计选择。

`evidence` 负责：

- 稳定
- 可复现
- 可审计
- 作为生产底座

`agent` 负责：

- 更灵活的分析过程
- 更自然的解释
- 更贴近真实分析师工作方式

一个成熟的分析 Agent，不应该只靠大模型。

更合理的结构是：

- 用代码保证事实和计算正确
- 用 Agent 组织分析步骤和表达方式

也就是：

- `evidence` 是地基
- `agent` 是分析师外壳
- `report` 是对业务的输出界面

## 未来可以继续扩展什么

从数据分析师视角，这个项目接下来最自然的扩展方向有这些。

- 增加更多指标
  - 如取消率、接单率、履约时长、客诉率
- 增加更多维度
  - 如渠道、活动、司机分层、商家类型
- 增加更多归因方法
  - 如环比、同比、贡献度分解、异常检测
- 增加更多业务角色报告
  - 如老板版、日报版、执行版
- 支持多表关联
  - 订单表、策略表、实验表、商家表、城市配置表
- 支持追问式分析
  - 如“为什么深圳是 migrated 出问题，不是 non_migrated？”

## 一句话总结

这个项目的本质，是把“数据分析师如何做一次归因分析”拆成三个稳定部分：

- 用代码拿到可靠证据
- 用 Agent 组织分析流程
- 用报告层把结论翻译给不同业务方

如果只想看结果，用 `report`。

如果想看事实，用 `evidence`。

如果想把这套体系发展成真正的分析助手，再看 `agent`。
