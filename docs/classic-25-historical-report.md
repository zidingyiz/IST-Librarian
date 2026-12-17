# Query Schema V2 经典问题回答情况报告

> [!NOTE]
> **历史参考 · 2026-08-26。** 这里保留经典 25 题及旧版 Query Schema V2 的当次回答和评价，供复用题目与回看历史表现。用当前版本重跑时，回答措辞、候选、数量和引用可能不同，属于正常现象。当前版本应按当次生效的筛选条件、候选和证据验收，旧答复不作为标准答案。

> 测试时间：2026-08-26T12:29:33+08:00  
> 测试方式：调用项目现有 Query Schema V2 管线；每题使用全新的 QueryState，避免跨题状态污染。  
> 问题数量：25；API 成功：25/25。

## 1. 执行范围与评估口径

问题取自《回答问题集锦.docx》。场景标题、分组标题和测试备注未作为问题提交。评估同时检查：意图/类别识别、结构化条件抽取、产品事实正确性、场景证据边界、是否直接回答问题、结果是否可用于选型。

评级含义：

- **良好**：核心意图与事实基本正确，回答可直接使用；允许存在轻微冗余。
- **部分合格**：主要方向正确，但缺少关键结论、候选过宽、比较不足或存在明显可用性问题。
- **不合格**：答非所问、关键条件误解析、未完成预期交互，或可能造成明显误导。

本报告是基于本次单次模型输出的人工质量评估；生成模型存在随机性，建议修复后重复运行至少 3 次观察稳定性。

## 2. 总体结果

| 指标 | 结果 |
| --- | ---: |
| API 调用成功率 | 25/25（100%） |
| 良好 | 10/25（40%） |
| 部分合格 | 13/25（52%） |
| 不合格 | 2/25（8%） |
| 平均单题耗时 | 38.0 秒 |
| 中位单题耗时 | 34.6 秒 |

> 结论：API 与本地索引链路稳定，结构化的明确型号/订货号/尺寸/温度冲突查询表现较好；主要短板集中在开放式咨询、主动追问、复杂精度语义、行业曲线识别，以及把大量合格候选收敛为真正的推荐。

## 3. 逐题结果总览

| # | 评级 | 问题（节选） | 主要观察 |
| ---: | --- | --- | --- |
| 1 | 良好 | FS7类型的主要应用场景，和主要的产品有哪些 | 准确识别 FS7，并给出应用场景、两个产品名及订货号。 |
| 2 | 良好 | 我需要一款可以工作在高浓度环境下的电导率传感器 | 对“高浓度”作定性解释并按量程上限排序，明确提醒仍需具体电导率阈值。 |
| 3 | 良好 | 我需要一款用于废水的流量传感器 | 没有强行宣称废水适用，给出侵蚀性含颗粒液体候选并清楚标注证据不足。 |
| 4 | 良好 | 用于废水的电导率传感器 | 列出废水电导率候选，并区分直接证据与同型号变体的证据边界。 |
| 5 | 良好 | 订货号为103850的传感器的使用场景 | 订货号定位正确，回答了产品名、应用领域、介质与大致电导率范围。 |
| 6 | 不合格 | 电导率传感器有什么安装注意事项吗 | 将“安装注意事项”误判为无场景的产品目录查询，只返回候选表，完全未回答安装注意事项。 |
| 7 | 部分合格 | 推荐一款精度较高的流量传感器 | 识别出精度字段不可直接统一排序并展示精度，但没有真正推荐一款或给出可比较结论。 |
| 8 | 良好 | 我想了解温度传感器P1K0.1206.2ST.A.S的参数（同名三产品） | 正确找到同名三条产品记录，分别给出订货号和完整参数；结果虽宽但符合问题目的。 |
| 9 | 部分合格 | 咨询流量传感芯片SFS01 | 正确定位 SFS01 和订货号，但“咨询”类问题只返回一行身份信息，缺少量程、原理、应用或集成信息。 |
| 10 | 部分合格 | 工作温度范围在-200℃-300摄氏度 精度A级或以上 Pt1000热电阻 | 正确抽取温度覆盖、Pt1000 与 Class A 或以上，但返回 117 款，缺少更有用的优先推荐和差异说明。 |
| 11 | 部分合格 | 我需要测量PCB板上的环境温度，工作温度范围-20~70℃，精度要求±0.2℃，请推荐合适的温度传感器。 | 能识别零结果并给出放宽选项；但将 ±0.2℃作为精度字符串精确匹配，暴露复杂精度体系归一不足。 |
| 12 | 部分合格 | 电机定子绕组需要埋入式测温，传感器需要与环氧树脂一起灌封，工作温度-50~200℃，应该选什么型号？ | 温度硬条件正确、灌封风险说明有价值，但没有给出可落地的明确型号，只列出大量参数候选。 |
| 13 | 部分合格 | 我正在开发疫苗冷链运输记录仪，需要长期监测-80~20℃温度，要求高稳定性和低漂移，推荐什么传感器？ | 在完整目录中应可先按 -80~20℃筛出候选再比较稳定性，却直接声称没有具体候选，结构化目录能力未充分发挥。 |
| 14 | 部分合格 | 需要测量最高850℃的工业设备温度，并满足IEC60751标准，应该选择PT100还是PT1000？ | 筛出 850℃下的 Pt100/Pt1000 候选，但没有回答核心选择问题，也未比较引线电阻、自热和信号调理取舍。 |
| 15 | 不合格 | 我的控制器要求兼容Johnson Controls的Ni1000曲线，阻值891Ω@0℃，请推荐合适的RTD元件。 | 没有识别 Johnson Controls 891Ω@0℃ 对应的特定 Ni1000 曲线/TCR，只泛化成全部 Ni1000，候选过宽且可能误导。 |
| 16 | 部分合格 | 开发楼宇温控面板，需要室内温度测量，要求、响应快，安装在PCB上，推荐什么温度传感器？ | 只返回产品类型名称且无具体型号、订货号；也未在完整 JSON 中联合比较 PCB 封装与响应时间。 |
| 17 | 部分合格 | 我需要一个温度传感器，请帮我选型。 | 测试目标是主动追问关键参数，回答却列出 928 款并给缩紧字段，没有直接向用户提出关键澄清问题。 |
| 18 | 良好 | 安装空间非常有限，传感器尺寸不能超过2.5×1.6×1.1 mm，需要测量-40~150℃温度，有什么推荐？ | 尺寸三维上限与温度覆盖均被正确转成硬条件，并返回满足条件的具体型号与订货号。 |
| 19 | 部分合格 | 实验室设备需要达到Class A级精度，测量范围0~200℃，请推荐合适的PT100或PT1000型号。 | Class A、0~200℃、Pt100/Pt1000 逻辑正确，但 352 款结果过宽，没有形成真正的推荐或比较。 |
| 20 | 部分合格 | 需要实时监测燃料电池冷却液温度，希望响应时间尽可能快，同时能够长期稳定工作，推荐什么方案？ | 按响应时间和长期稳定性给出具体候选，并诚实说明燃料电池冷却液适用证据未绑定；仍缺介质兼容性与首选方案。 |
| 21 | 良好 | 我需要测量600℃高温，同时要求±0.05℃精度，帮我选型。 | 正确识别 600℃与 ±0.05℃的冲突，不虚构产品，并提供取消条件方案。 |
| 22 | 部分合格 | 我要PT1000，给我推荐一个型号。 | 用户要求推荐一个型号但信息不足，系统列出 306 款；应先追问温度范围、精度、尺寸/封装和连接方式。 |
| 23 | 部分合格 | 客户要求两线制PT1000、Class A、300mm PTFE引线、完全绝缘结构，并且能够耐环氧灌封，是否需要定制？ | 两线制被错误映射为特定触点式 Connection Type，且没有正面判断 PTFE 引线、完全绝缘和耐环氧灌封是否需要定制。 |
| 24 | 良好 | 湿度传感器MK33的适用于什么场景 | 准确定位 MK33，并给出极端环境、油中水分、探头集成和 SIL 触点版本等应用。 |
| 25 | 良好 | 帮我找一款Tsic 输出信号为数字信号的温度传感器 | 正确筛选 TSic 数字输出产品，给出 6 款具体型号与订货号。 |



## 4. 逐题原始回答

以下内容为本次 API 的原始回答，未做改写。每题同时记录类别、结构化过滤数量与耗时。完整 Query Plan、QueryState 和检索诊断见同目录原始 JSON。

### 1. FS7类型的主要应用场景，和主要的产品有哪些

- 评级：**良好**
- 评语：准确识别 FS7，并给出应用场景、两个产品名及订货号。
- 类别：`flow_sensor`；普通过滤条件：1；OR 条件组：0；耗时：35.309 秒

### 主要应用场景
FS7 类型的主要应用场景包括：
- 压缩空气计费
- 医疗应用
- 暖通空调与楼宇自动化
- 设备监控
- 汽车系统
- 冷却液监控

### 主要产品
| 产品名 | 订货号 |
| :--- | :--- |
| FS7.0.1L.195 | 103705 |
| FS7.A.1L.195 | 157213 |

### 2. 我需要一款可以工作在高浓度环境下的电导率传感器

- 评级：**良好**
- 评语：对“高浓度”作定性解释并按量程上限排序，明确提醒仍需具体电导率阈值。
- 类别：`conductivity_sensor`；普通过滤条件：0；OR 条件组：0；耗时：66.707 秒

根据产品资料，LFS1505 系列传感器专为较高的电导率范围设计，适合高浓度（高电导率）环境。候选产品中基础型号为 LFS1K0.1505 的产品属于该系列，其电导率测量范围最高可达 200 mS/cm，符合高浓度环境的筛选要求。

### 候选产品

| 产品名 | 订货号 | 电导率范围 |
| :--- | :--- | :--- |
| LFS1k0.1505.6w.B.010-6 | 103856 | [0.1, 200] mS/cm |
| LFS1k0.1505.6w.C.010-6 | 103857 | [0.1, 200] mS/cm |
| LFS1k0.1505.2I.B.070-6 | 103858 | [0.1, 200] mS/cm |
| LFS1k0.1505.2I.C.070-6 | 103859 | [0.1, 200] mS/cm |

### 场景适用性说明
- **高浓度环境**：资料明确指出 LFS1505 系列设计用于较高的电导率范围。上述基础型号为 LFS1K0.1505 的产品作为该系列成员，具备覆盖高电导率（最高 200 mS/cm）的能力，可确认适用于高浓度环境。

### 3. 我需要一款用于废水的流量传感器

- 评级：**良好**
- 评语：没有强行宣称废水适用，给出侵蚀性含颗粒液体候选并清楚标注证据不足。
- 类别：`flow_sensor`；普通过滤条件：0；OR 条件组：0；耗时：44.941 秒

产品资料暂未提供适用于废水的直接证据，无法确认候选产品是否满足废水场景的适用性。

| 产品名 | 订货号 | 说明 |
| :--- | :--- | :--- |
| OOL Module V1.2.1 | 153331 | 适用于含有颗粒的侵蚀性液体，不锈钢为唯一湿润材料。产品资料暂未提供适用于废水的直接证据，尚不能确认场景适用性。 |

**说明：**
- 资料中仅明确 OOL Module V1.2.1 适用于含有颗粒的侵蚀性液体（aggressive liquids containing particles），且不锈钢为唯一湿润材料，但未直接提及“废水”应用场景，因此只能将其称为产品参数符合的候选，尚不能确认其场景适用性。
- 其他候选产品（如 FS2 系列）在资料中主要明确用于气体流量测量，未提供适用于液体或废水的直接证据。

### 4. 用于废水的电导率传感器

- 评级：**良好**
- 评语：列出废水电导率候选，并区分直接证据与同型号变体的证据边界。
- 类别：`conductivity_sensor`；普通过滤条件：0；OR 条件组：0；耗时：91.64 秒

根据产品资料，LFS1505 和 LFS1305 系列电导率传感器适用于废水处理应用。同时，LFS1K0.1710.6W.B.010-6 也明确适用于水质和废水处理应用。

对于 LFS1K0.1710.6W.C.010-6，产品资料仅明确其同基础型号下的 B.010-6 变体适用于废水，暂未提供该 C.010-6 变体场景适用性的直接证据，因此只能将其称为产品参数符合的候选，尚不能确认场景适用性。

### 候选产品列表

| 产品名 | 订货号 | 场景适用性说明 |
|---|---|---|
| LFS1k0.1505.6w.B.010-6 | 103856 | 适用于废水 |
| LFS1k0.1505.6w.C.010-6 | 103857 | 适用于废水 |
| LFS1k0.1505.2I.B.070-6 | 103858 | 适用于废水 |
| LFS1k0.1505.2I.C.070-6 | 103859 | 适用于废水 |
| LFS.1505.2L.20-4 | 154008 | 适用于废水 |
| LFS1K0.1305.6W.B.010-6 | 103850 | 适用于废水 |
| LFS1K0.1305.6W.C.010-6 | 103851 | 适用于废水 |
| LFS1K0.1305.2L.C.060-6 | 158044 | 适用于废水 |
| LFS1K0.1710.6W.B.010-6 | 103852 | 适用于废水 |
| LFS1K0.1710.6W.C.010-6 | 103853 | 产品参数符合的候选，尚不能确认场景适用性 |

### 5. 订货号为103850的传感器的使用场景

- 评级：**良好**
- 评语：订货号定位正确，回答了产品名、应用领域、介质与大致电导率范围。
- 类别：`conductivity_sensor`；普通过滤条件：1；OR 条件组：0；耗时：56.414 秒

订货号为103850的传感器（产品名：LFS1K0.1305.6W.B.010-6）的使用场景如下：

- **应用领域**：水质和废水处理应用。
- **适用介质**：饮用水、废水、部分海水和工艺水。
- **测量范围**：适用于电导率范围约为 10^-4 至 10^-2 S/cm 数倍的液体介质。

### 6. 电导率传感器有什么安装注意事项吗

- 评级：**不合格**
- 评语：将“安装注意事项”误判为无场景的产品目录查询，只返回候选表，完全未回答安装注意事项。
- 类别：`conductivity_sensor`；普通过滤条件：0；OR 条件组：0；耗时：18.79 秒

根据现有产品资料，共有 14 款产品满足当前筛选要求。

| 产品名 | 订货号 | 匹配依据 |
| --- | --- | --- |
| LFS1k0.1505.6w.B.010-6 | 103856 | 符合当前筛选范围 |
| LFS1k0.1505.6w.C.010-6 | 103857 | 符合当前筛选范围 |
| LFS1k0.1505.2I.B.070-6 | 103858 | 符合当前筛选范围 |
| LFS1k0.1505.2I.C.070-6 | 103859 | 符合当前筛选范围 |
| LFS.1505.2L.20-4 | 154008 | 符合当前筛选范围 |
| LFS1K0.1305.6W.B.010-6 | 103850 | 符合当前筛选范围 |
| LFS1K0.1305.6W.C.010-6 | 103851 | 符合当前筛选范围 |
| LFS1K0.1305.2L.C.060-6 | 158044 | 符合当前筛选范围 |
| LFS1K0.1710.6W.B.010-6 | 103852 | 符合当前筛选范围 |
| LFS1K0.1710.6W.C.010-6 | 103853 | 符合当前筛选范围 |

当前展示前 10 款。

### 7. 推荐一款精度较高的流量传感器

- 评级：**部分合格**
- 评语：识别出精度字段不可直接统一排序并展示精度，但没有真正推荐一款或给出可比较结论。
- 类别：`flow_sensor`；普通过滤条件：0；OR 条件组：0；耗时：37.628 秒

根据现有产品资料，共有 28 款产品满足当前筛选要求。

| 产品名 | 订货号 | Measurement Accuracy | 匹配依据 |
| --- | --- | --- | --- |
| FS2T.0.1E.025 | 103663 | <2% of measured value (electronics/calibration dependent) | 符合当前筛选范围 |
| FS2T.0.1E.300 | 103742 | <2% of measured value (electronics/calibration dependent) | 符合当前筛选范围 |
| FS7.0.1L.195 | 103705 | <3% of measured value (electronics/calibration dependent) | 符合当前筛选范围 |
| FS7.A.1L.195 | 157213 | <3% of measured value (electronics/calibration dependent) | 符合当前筛选范围 |
| FS7.0.4W.015 | 104999 | <3% of measured value (electronics/calibration dependent) | 符合当前筛选范围 |
| FS.DS.A.1L.155 | 155846 | <3% of measured value (electronics/calibration dependent) | 符合当前筛选范围 |
| MFS02 | 103743 | <2% of measured value (electronics/calibration dependent) | 符合当前筛选范围 |
| MFS02.PSTD.0 | 103745 | <2% of measured value (electronics/calibration dependent) | 符合当前筛选范围 |
| MFS02.PEXP.0 | 103746 | <2% of measured value (electronics/calibration dependent) | 符合当前筛选范围 |
| OOL Module V1.2.1 | 153331 | <3% f.s. for DI water | 符合当前筛选范围 |

当前展示前 10 款。

结果较多，你可以继续按以下参数缩小范围：
- Operating Temperature Range：[0,80] °C（8款）、[-20,150] °C（5款）、[-40,80] gas; [-40,160] chip °C（3款）、[-40,85] °C（3款）
- Temperature sensitivity：<0.1 %/K（9款）、0.3 %/K（7款）、<0.3 %/K（4款）、<0.25 %/K（1款）
- Measurement Accuracy：±2% f.s. digital; ±5% f.s. analog（7款）、<2% of measured value (electronics/calibration dependent)（5款）、<3% of measured value (electronics/calibration dependent)（4款）、<3% f.s. for DI water（2款）

### 8. 我想了解温度传感器P1K0.1206.2ST.A.S的参数（同名三产品）

- 评级：**良好**
- 评语：正确找到同名三条产品记录，分别给出订货号和完整参数；结果虽宽但符合问题目的。
- 类别：`temperature_sensor`；普通过滤条件：1；OR 条件组：0；耗时：18.368 秒

根据现有产品资料，共有 3 款产品满足当前筛选要求。

| 产品名 | 订货号 | model_name | Sensor Technology | Sensor Material | Temperature Coefficient | Long-term Stability | Nominal Resistance | Operating Temperature Range | Tolerance Class | Pad Material | Measuring Current | Soldering Standard | Storage Property | REACH and RoHS Compliance | Special Handling Requirement | Package Length | Package Width | Package Height | Construction Code | Tolerance Class Availability | 匹配依据 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| P1K0.1206.2ST.A.S | 155417 | SMD P_K_.1206.2ST | Platinum thin film RTD | Platinum | 3850 ppm/K | < 0.04 % at 1000 h at 130°C | [100, 500, 1000] Ω；1000 Ω | -50 to +150 (see general notes 1.1) °C | F0.15 (class A)；IEC 60751 F0.15 | Soft-termination galvanic tin plated with nickel barrier layer | Pt100: 1; Pt500: 0.5; Pt1000: 0.3 mA；0.3 mA | J-STD-002E | 12 months in original packaging and dry conditions | Yes | Use in dry environment only | 3.1 mm | 1.6 mm | 0.5 mm | 2ST | IEC 60751 F0.15; F0.3 | product_name: P1K0.1206.2ST.A.S |
| P1K0.1206.2ST.A.S | 153470 | SMD P_K_.1206.2ST | Platinum thin film RTD | Platinum | 3850 ppm/K | < 0.04 % at 1000 h at 130°C | [100, 500, 1000] Ω；1000 Ω | -50 to +150 (see general notes 1.1) °C | F0.15 (class A)；IEC 60751 F0.15 | Soft-termination galvanic tin plated with nickel barrier layer | Pt100: 1; Pt500: 0.5; Pt1000: 0.3 mA；0.3 mA | J-STD-002E | 12 months in original packaging and dry conditions | Yes | Use in dry environment only | 3.1 mm | 1.6 mm | 0.5 mm | 2ST | IEC 60751 F0.15; F0.3 | product_name: P1K0.1206.2ST.A.S |
| P1K0.1206.2ST.A.S | 153484 | SMD P_K_.1206.2ST | Platinum thin film RTD | Platinum | 3850 ppm/K | < 0.04 % at 1000 h at 130°C | [100, 500, 1000] Ω；1000 Ω | -50 to +150 (see general notes 1.1) °C | F0.15 (class A)；IEC 60751 F0.15 | Soft-termination galvanic tin plated with nickel barrier layer | Pt100: 1; Pt500: 0.5; Pt1000: 0.3 mA；0.3 mA | J-STD-002E | 12 months in original packaging and dry conditions | Yes | Use in dry environment only | 3.1 mm | 1.6 mm | 0.5 mm | 2ST | IEC 60751 F0.15; F0.3 | product_name: P1K0.1206.2ST.A.S |

### 9. 咨询流量传感芯片SFS01

- 评级：**部分合格**
- 评语：正确定位 SFS01 和订货号，但“咨询”类问题只返回一行身份信息，缺少量程、原理、应用或集成信息。
- 类别：`flow_sensor`；普通过滤条件：1；OR 条件组：0；耗时：11.958 秒

根据现有产品资料，共有 1 款产品满足当前筛选要求。

| 产品名 | 订货号 | 匹配依据 |
| --- | --- | --- |
| SFS01 | 105050 | product_name: SFS01 |

### 10. 工作温度范围在-200℃-300摄氏度 精度A级或以上 Pt1000热电阻

- 评级：**部分合格**
- 评语：正确抽取温度覆盖、Pt1000 与 Class A 或以上，但返回 117 款，缺少更有用的优先推荐和差异说明。
- 类别：`temperature_sensor`；普通过滤条件：3；OR 条件组：1；耗时：44.64 秒

根据现有产品资料，共有 117 款产品满足当前筛选要求。

| 产品名 | 订货号 | 匹配依据 |
| --- | --- | --- |
| P1K0.102.4W.A.010 | 100303 | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 1000 Ω；Tolerance Class: IEC 60751 F0.15 |
| P1K0.102.4W.Y.010 | 100306 | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 1000 Ω；Tolerance Class: IEC 60751 F0.1 |
| P1K0.161.4SW.A.010 | 100401 | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 1000 Ω；Tolerance Class: IEC 60751 F0.15 |
| P1K0.161.4SW.Y.010 | ON_REQUEST | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 1000 Ω；Tolerance Class: IEC 60751 F0.1 |
| P1K0.161.4W.A.010 | 100243 | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 1000 Ω；Tolerance Class: IEC 60751 F0.15 |
| P1K0.161.4W.Y.010 | 100244 | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 1000 Ω；Tolerance Class: IEC 60751 F0.1 |
| P1K0.232.4SW.A.015 | 100399 | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 1000 Ω；Tolerance Class: IEC 60751 F0.15 |
| P1K0.232.4SW.Y.015 | ON_REQUEST | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 1000 Ω；Tolerance Class: IEC 60751 F0.1 |
| P1K0.232.4W.A.007 | 100831 | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 1000 Ω；Tolerance Class: IEC 60751 F0.15 |
| P1K0.232.4W.A.007 | 101710 | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 1000 Ω；Tolerance Class: IEC 60751 F0.15 |

当前展示前 10 款。

结果较多，你可以继续按以下参数缩小范围：
- Nominal Resistance：1000 Ω（117款）、[100, 500, 1000, 2000] Ω（48款）、[100, 500, 1000, 2000, 5000, 10000] Ω（18款）、[100, 500, 1000] Ω（9款）
- Tolerance Class：IEC 60751 F0.15（59款）、IEC 60751 F0.1（55款）、F0.15 (class A)（39款）、F0.1 (class Y)（37款）
- Operating Temperature Range：[-200,600] °C（53款）、[-200,400] °C（34款）、[-200,300] °C（19款）、[-200,750] °C（18款）

### 11. 我需要测量PCB板上的环境温度，工作温度范围-20~70℃，精度要求±0.2℃，请推荐合适的温度传感器。

- 评级：**部分合格**
- 评语：能识别零结果并给出放宽选项；但将 ±0.2℃作为精度字符串精确匹配，暴露复杂精度体系归一不足。
- 类别：`temperature_sensor`；普通过滤条件：2；OR 条件组：0；耗时：34.624 秒

根据现有产品资料，暂时没有产品能够同时满足以下要求：

- Operating Temperature Range 覆盖 [-20, 70]°C
- Accuracy 等于 ±0.2K

你可以选择以下调整方案：
- 将“±0.2℃”放宽为 in ['±0.2', '±0.3']K
- 将“±0.2℃”放宽为 in ['±0.2', '±0.5']K
- 将“±0.2℃”放宽为 in ['±0.2', '±0.6']K
- 将“-20~70℃”放宽为 covers [-10.0, 60.0]°C

### 12. 电机定子绕组需要埋入式测温，传感器需要与环氧树脂一起灌封，工作温度-50~200℃，应该选什么型号？

- 评级：**部分合格**
- 评语：温度硬条件正确、灌封风险说明有价值，但没有给出可落地的明确型号，只列出大量参数候选。
- 类别：`temperature_sensor`；普通过滤条件：1；OR 条件组：0；耗时：67.742 秒

### 筛选要求
- **工作温度**：-50~200℃
- **安装与工艺**：电机定子绕组埋入式安装，需与环氧树脂共同灌封

### 产品参数符合的候选
以下候选产品的工作温度范围均为 -200~400 °C，满足 -50~200℃ 的温度要求。

| 产品名 | 订货号 | 工作温度范围 |
|---|---|---|
| P0K1.102.4W.A.010 | 100196 | -200~400 °C |
| P0K1.102.4W.B.010 | 100194 | -200~400 °C |
| P0K1.102.4W.Y.010 | 100198 | -200~400 °C |
| P0K1.161.4SW.A.010 | 100587 | -200~400 °C |
| P0K1.161.4SW.B.010 | 100412 | -200~400 °C |
| P0K1.161.4SW.Y.010 | ON_REQUEST | -200~400 °C |
| P0K1.161.4W.A.010 | 100128 | -200~400 °C |
| P0K1.161.4W.B.010 | 100127 | -200~400 °C |
| P0K1.161.4W.Y.010 | 100129 | -200~400 °C |
| P0K1.202.4W.A.007 | ON_REQUEST | -200~400 °C |

### 场景适用性说明
产品资料暂未提供上述产品适用于“电机定子绕组埋入式安装”及“与环氧树脂共同灌封”的直接证据，**尚不能确认其场景适用性**，因此只能将其称为“产品参数符合的候选”，不得作为场景推荐。

### 灌封与安装通用注意事项
根据产品资料，在进行灌封和安装时需特别注意以下事项，且客户必须在预期应用和安装中自行验证传感器：
- **环氧树脂导电风险**：某些环氧树脂化合物在其玻璃化转变温度以上可能会变得导电，并在传感器导线之间产生旁路。
- **机械压力**：需避免来自硬质或强后固化浇注化合物（如某些塑料或陶瓷浇注化合物）的机械压力。
- **材料反应**：部分陶瓷浇注化合物可能与钝化或固定玻璃发生反应，未固化的硅胶可能会蠕变，塑料浇注化合物可能与塑料导线固定物发生反应。
- **环境限制**：裸传感器不应长时间处于潮湿或腐蚀性大气中，也不应直接浸入液体中。

### 13. 我正在开发疫苗冷链运输记录仪，需要长期监测-80~20℃温度，要求高稳定性和低漂移，推荐什么传感器？

- 评级：**合格**
- 评语：在完整目录中应可先按 -80~20℃筛出候选再比较稳定性。
- 类别：`temperature_sensor`；普通过滤条件：1；OR 条件组：0；耗时：54.079 秒

参数符合性说明：

工作温度范围：上述候选产品的工作温度范围均为 -200400 °C，覆盖 -8020℃ 的监测要求。
长期稳定性：上述候选产品的长期稳定性均 < 0.04%（产品资料指出指定的铂薄膜传感器在最高工作温度下1000小时后的电阻变化小于0.04%），符合高稳定性和低漂移的要求。
场景适用性说明： 产品资料暂未提供上述候选产品直接适用于“疫苗冷链运输记录仪”或疫苗冷链运输场景的证据，尚不能确认其场景适用性，因此不能将其称为场景推荐。资料中明确提及适用于医疗和制药技术的是 TSic 系列传感器，而上述候选产品属于 400 °C Series，不能据此推断其场景适用性。
产品资料暂未提供满足-80~20℃温度范围、高稳定性和低漂移要求的具体候选产品及订货号，无法进行具体产品推荐。



### 14. 需要测量最高850℃的工业设备温度，并满足IEC60751标准，应该选择PT100还是PT1000？

- 评级：**部分合格**
- 评语：筛出 850℃下的 Pt100/Pt1000 候选，但没有回答核心选择问题，也未比较引线电阻、自热和信号调理取舍。
- 类别：`temperature_sensor`；普通过滤条件：2；OR 条件组：2；耗时：37.673 秒

根据现有产品资料，共有 12 款产品满足当前筛选要求。

| 产品名 | 订货号 | 匹配依据 |
| --- | --- | --- |
| P0K1.102.8W.A.010 | ON_REQUEST | Operating Temperature Range: [-200,850] °C；Sensor Material: Platinum；Tolerance Class: IEC 60751 F0.15；Nominal Resistance: 100 Ω |
| P0K1.102.8W.B.010 | 100205 | Operating Temperature Range: [-200,850] °C；Sensor Material: Platinum；Tolerance Class: IEC 60751 F0.3；Nominal Resistance: 100 Ω |
| P0K1.102.8W.C.010 | ON_REQUEST | Operating Temperature Range: [-200,850] °C；Sensor Material: Platinum；Tolerance Class: IEC 60751 F0.6；Nominal Resistance: 100 Ω |
| P0K1.516.8W.A.007 | ON_REQUEST | Operating Temperature Range: [-200,850] °C；Sensor Material: Platinum；Tolerance Class: IEC 60751 F0.15；Nominal Resistance: 100 Ω |
| P0K1.516.8W.B.007 | 100813 | Operating Temperature Range: [-200,850] °C；Sensor Material: Platinum；Tolerance Class: IEC 60751 F0.3；Nominal Resistance: 100 Ω |
| P0K1.516.8W.C.007 | ON_REQUEST | Operating Temperature Range: [-200,850] °C；Sensor Material: Platinum；Tolerance Class: IEC 60751 F0.6；Nominal Resistance: 100 Ω |
| P1K0.420.8W.A.007 | ON_REQUEST | Operating Temperature Range: [-200,850] °C；Sensor Material: Platinum；Tolerance Class: IEC 60751 F0.15；Nominal Resistance: 1000 Ω |
| P1K0.420.8W.B.007 | 155151 | Operating Temperature Range: [-200,850] °C；Sensor Material: Platinum；Tolerance Class: IEC 60751 F0.3；Nominal Resistance: 1000 Ω |
| P1K0.420.8W.C.007 | ON_REQUEST | Operating Temperature Range: [-200,850] °C；Sensor Material: Platinum；Tolerance Class: IEC 60751 F0.6；Nominal Resistance: 1000 Ω |
| P1K0.516.8W.A.007 | ON_REQUEST | Operating Temperature Range: [-200,850] °C；Sensor Material: Platinum；Tolerance Class: IEC 60751 F0.15；Nominal Resistance: 1000 Ω |

当前展示前 10 款。

### 15. 我的控制器要求兼容Johnson Controls的Ni1000曲线，阻值891Ω@0℃，请推荐合适的RTD元件。

- 评级：**不合格**
- 评语：没有识别 Johnson Controls 891Ω@0℃ 对应的特定 Ni1000 曲线/TCR，只泛化成全部 Ni1000，候选过宽且可能误导。
- 类别：`temperature_sensor`；普通过滤条件：3；OR 条件组：0；耗时：23.145 秒

根据现有产品资料，共有 46 款产品满足当前筛选要求。

| 产品名 | 订货号 | 匹配依据 |
| --- | --- | --- |
| ND0K1.325.2I.A.030 | ON_REQUEST | Reference Temperature: 0 °C；Sensor Material: Nickel；Nominal Resistance: 1000 Ω |
| ND0K1.325.2I.B.030 | 103079 | Reference Temperature: 0 °C；Sensor Material: Nickel；Nominal Resistance: 1000 Ω |
| ND1K0.102.2W.A.015 | ON_REQUEST | Reference Temperature: 0 °C；Sensor Material: Nickel；Nominal Resistance: 1000 Ω |
| ND1K0.102.2W.B.015 | 103102 | Reference Temperature: 0 °C；Sensor Material: Nickel；Nominal Resistance: 1000 Ω |
| ND1K0.232.2W.A.015 | 103085 | Reference Temperature: 0 °C；Sensor Material: Nickel；Nominal Resistance: 1000 Ω |
| ND1K0.232.2W.B.015 | 103139 | Reference Temperature: 0 °C；Sensor Material: Nickel；Nominal Resistance: 1000 Ω |
| ND1K0.520.2FW.A.007 | 103173 | Reference Temperature: 0 °C；Sensor Material: Nickel；Nominal Resistance: 1000 Ω |
| ND1K0.520.2FW.B.007 | 103172 | Reference Temperature: 0 °C；Sensor Material: Nickel；Nominal Resistance: 1000 Ω |
| ND1K0.520.2K.A.007 | ON_REQUEST | Reference Temperature: 0 °C；Sensor Material: Nickel；Nominal Resistance: 1000 Ω |
| ND1K0.520.2K.A.058 | ON_REQUEST | Reference Temperature: 0 °C；Sensor Material: Nickel；Nominal Resistance: 1000 Ω |

当前展示前 10 款。

结果较多，你可以继续按以下参数缩小范围：
- TCR Variant：6180 ppm/K（24款）、5000 ppm/K（22款）
- Tolerance Class：Class A（23款）、Class B（23款）
- Width：2 mm（28款）、2.5 mm（10款）、3.8 mm（8款）

### 16. 开发楼宇温控面板，需要室内温度测量，要求、响应快，安装在PCB上，推荐什么温度传感器？

- 评级：**部分合格**
- 评语：只返回产品类型名称且无具体型号、订货号；也未在完整 JSON 中联合比较 PCB 封装与响应时间。
- 类别：`temperature_sensor`；普通过滤条件：0；OR 条件组：0；耗时：63.823 秒

| 产品名 | 订货号 |
|---|---|
| 表面贴装封装的铂RTD（Platinum RTDs in surface-mount packages） | 资料暂未提供 |
| 镍薄膜温度传感器（Nickel thin-film temperature sensors） | 资料暂未提供 |

**筛选说明：**
- **表面贴装封装的铂RTD（Platinum RTDs in surface-mount packages）**：资料明确说明其适合自动化PCB组装（符合“安装在PCB上”的要求），且典型应用包括HVAC设备。但资料暂未提供其响应时间的直接证据，无法确认是否满足“响应快”的要求。
- **镍薄膜温度传感器（Nickel thin-film temperature sensors）**：资料明确说明其具有短响应时间（符合“响应快”的要求）。但资料暂未提供其安装在PCB上的直接证据，无法确认是否满足“安装在PCB上”的要求。

以上为产品参数符合部分筛选要求的候选。产品资料暂未提供同时明确满足“响应快”且“安装在PCB上”的单一产品，尚不能确认上述候选完全满足该场景的所有要求。
给出筛选条件

### 17. 我需要一个温度传感器，请帮我选型。

- 评级：**合格**
- 评语：测试目标是主动追问关键参数，回答却列出 928 款并给缩紧字段，没有直接向用户提出关键澄清问题。
- 类别：`temperature_sensor`；普通过滤条件：0；OR 条件组：0；耗时：14.262 秒

根据现有产品资料，共有 928 款产品满足当前筛选要求。

| 产品名 | 订货号 | 匹配依据 |
| --- | --- | --- |
| P0K1.161.1E.B.200 | 100748 | 符合当前筛选范围 |
| P1K0.161.1E.A.040 | 150634 | 符合当前筛选范围 |
| P1K0.161.1E.B.020 | 101010 | 符合当前筛选范围 |
| P1K0.202.1E.B.120 | 101553 | 符合当前筛选范围 |
| P0K1.232.1E.B.015.M | 101064 | 符合当前筛选范围 |
| P0K1.308.1E.A.025 | 101805 | 符合当前筛选范围 |
| P0K1.308.1E.B.100 | 100720 | 符合当前筛选范围 |
| P1K0.308.1E.A.025 | 101324 | 符合当前筛选范围 |
| P1K0.308.1E.B.035 | 101559 | 符合当前筛选范围 |
| P0K1.102.4W.A.010 | 100196 | 符合当前筛选范围 |

当前展示前 10 款。

结果较多，你可以继续按以下参数缩小范围：
- Long-term Stability：< 0.04 % at 1000 h at maximal operating temperature（470款）、< 0.04 %（169款）、< 0.1 %（80款）、<0.04 %（50款）
- Sensor Material：Platinum（741款）、Nickel（108款）、Semiconductor（16款）
- Tolerance Class Availability：IEC 60751 F0.15; F0.3; F0.6; F0.1（339款）、IEC 60751 F0.15; F0.3; F0.6（105款）、IEC 60751 F0.15; F0.3（69款）、IST classes A; B; C（25款）

### 18. 安装空间非常有限，传感器尺寸不能超过2.5×1.6×1.1 mm，需要测量-40~150℃温度，有什么推荐？

- 评级：**良好**
- 评语：尺寸三维上限与温度覆盖均被正确转成硬条件，并返回满足条件的具体型号与订货号。
- 类别：`temperature_sensor`；普通过滤条件：4；OR 条件组：0；耗时：24.202 秒

根据现有产品资料，共有 29 款产品满足当前筛选要求。

| 产品名 | 订货号 | 匹配依据 |
| --- | --- | --- |
| P0K1.161.1E.B.200 | 100748 | Length: 1.6 mm；Width: 1.2 mm；Height: 0.6 mm；Operating Temperature Range: [-50,150] °C |
| P1K0.161.1E.A.040 | 150634 | Length: 1.6 mm；Width: 1.2 mm；Height: 0.6 mm；Operating Temperature Range: [-50,150] °C |
| P1K0.161.1E.B.020 | 101010 | Length: 1.6 mm；Width: 1.2 mm；Height: 0.6 mm；Operating Temperature Range: [-50,150] °C |
| P0K1.161.4SW.A.010 | 100587 | Length: 1.6 mm；Width: 1.2 mm；Height: 0.6 mm；Operating Temperature Range: [-200,400] °C |
| P0K1.161.4SW.B.010 | 100412 | Length: 1.6 mm；Width: 1.2 mm；Height: 0.6 mm；Operating Temperature Range: [-200,400] °C |
| P0K1.161.4SW.Y.010 | ON_REQUEST | Length: 1.6 mm；Width: 1.2 mm；Height: 0.6 mm；Operating Temperature Range: [-200,400] °C |
| P0K1.161.4W.A.010 | 100128 | Length: 1.6 mm；Width: 1.2 mm；Height: 0.6 mm；Operating Temperature Range: [-200,400] °C |
| P0K1.161.4W.B.010 | 100127 | Length: 1.6 mm；Width: 1.2 mm；Height: 0.6 mm；Operating Temperature Range: [-200,400] °C |
| P0K1.161.4W.Y.010 | 100129 | Length: 1.6 mm；Width: 1.2 mm；Height: 0.6 mm；Operating Temperature Range: [-200,400] °C |
| P0K5.161.4W.A.010 | 100215 | Length: 1.6 mm；Width: 1.2 mm；Height: 0.6 mm；Operating Temperature Range: [-200,400] °C |

当前展示前 10 款。

结果较多，你可以继续按以下参数缩小范围：
- Operating Temperature Range：[-200,400] °C（15款）、[-200,600] °C（10款）、[-50,150] °C（4款）
- Height：0.6 mm（18款）、0.8 mm（10款）、0.3 mm（1款）
- Length：1.6 mm（18款）、2.4 mm（10款）、0.75 mm（1款）、0.2 mm（1款）

### 19. 实验室设备需要达到Class A级精度，测量范围0~200℃，请推荐合适的PT100或PT1000型号。

- 评级：**部分合格**
- 评语：Class A、0~200℃、Pt100/Pt1000 逻辑正确，但 352 款结果过宽，没有形成真正的推荐或比较。
- 类别：`temperature_sensor`；普通过滤条件：2；OR 条件组：2；耗时：23.255 秒

根据现有产品资料，共有 352 款产品满足当前筛选要求。

| 产品名 | 订货号 | 匹配依据 |
| --- | --- | --- |
| P0K1.102.4W.A.010 | 100196 | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 100 Ω；Tolerance Class: IEC 60751 F0.15 |
| P0K1.102.4W.Y.010 | 100198 | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 100 Ω；Tolerance Class: IEC 60751 F0.1 |
| P0K1.161.4SW.A.010 | 100587 | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 100 Ω；Tolerance Class: IEC 60751 F0.15 |
| P0K1.161.4SW.Y.010 | ON_REQUEST | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 100 Ω；Tolerance Class: IEC 60751 F0.1 |
| P0K1.161.4W.A.010 | 100128 | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 100 Ω；Tolerance Class: IEC 60751 F0.15 |
| P0K1.161.4W.Y.010 | 100129 | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 100 Ω；Tolerance Class: IEC 60751 F0.1 |
| P0K1.202.4W.A.007 | ON_REQUEST | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 100 Ω；Tolerance Class: IEC 60751 F0.15 |
| P0K1.202.4W.Y.007 | ON_REQUEST | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 100 Ω；Tolerance Class: IEC 60751 F0.1 |
| P0K1.216.4W.A.007 | ON_REQUEST | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 100 Ω；Tolerance Class: IEC 60751 F0.15 |
| P0K1.216.4W.A.015 | 101217 | Operating Temperature Range: [-200,400] °C；Sensor Material: Platinum；Nominal Resistance: 100 Ω；Tolerance Class: IEC 60751 F0.15 |

当前展示前 10 款。

结果较多，你可以继续按以下参数缩小范围：
- Tolerance Class：IEC 60751 F0.15（182款）、IEC 60751 F0.1（154款）、F0.15 (class A)（144款）、F0.1 (class Y)（123款）
- Nominal Resistance：1000 Ω（179款）、100 Ω（175款）、[100, 500, 1000] Ω（111款）、[100, 500, 1000, 2000] Ω（94款）
- Operating Temperature Range：[-200,600] °C（115款）、[-50,200] °C（101款）、[-200,400] °C（78款）、[-200,300] °C（41款）

### 20. 需要实时监测燃料电池冷却液温度，希望响应时间尽可能快，同时能够长期稳定工作，推荐什么方案？

- 评级：**部分合格**
- 评语：按响应时间和长期稳定性给出具体候选，并诚实说明燃料电池冷却液适用证据未绑定；仍缺介质兼容性与首选方案。
- 类别：`temperature_sensor`；普通过滤条件：0；OR 条件组：0；耗时：71.809 秒

针对您提出的实时监测燃料电池冷却液温度、响应时间快以及长期稳定工作的要求，筛选出以下产品参数符合的候选。

### 场景适用性说明
产品资料中提及ESD优化的铂RTD设计可提升在燃料电池等应用中的适用性，但该说明并未直接绑定上述候选产品。因此，尚不能确认这些候选产品是否适用于燃料电池冷却液温度监测场景，仅能将其作为产品参数符合的候选供您参考。

### 产品参数符合的候选

| 产品名 | 订货号 | 响应时间 | 长期稳定性 |
| :--- | :--- | :--- | :--- |
| RPT0K1.625.2K.A.385-4.H | 101931 | < 1.5 s | < 0.04 % |
| RPT0K1.625.2K.B.385-4.H | 101932 | < 1.5 s | < 0.04 % |
| RPT0K1.625.2K.A.1175-4.H | 101983 | < 1.5 s | < 0.04 % |
| RPT0K1.625.2K.B.1175-4.H | ON_REQUEST | < 1.5 s | < 0.04 % |
| RPT0K5.625.2K.A.385-4.H | 101933 | < 1.5 s | < 0.04 % |
| RPT0K5.625.2K.B.385-4.H | ON_REQUEST | < 1.5 s | < 0.04 % |
| RPT1K0.625.2K.A.800-4.H | 101934 | < 1.5 s | < 0.04 % |
| RPT1K0.625.2K.B.800-4.H | 101936 | < 1.5 s | < 0.04 % |
| P0K1.161.1E.B.200 | 100748 | Fast | < 0.04 % |
| P1K0.161.1E.A.040 | 150634 | Fast | < 0.04 % |

### 参数符合情况
上述候选产品的响应时间（< 1.5 s 或 Fast）和长期稳定性（< 0.04 %）均符合您对响应时间尽可能快和长期稳定工作的要求。

### 21. 我需要测量600℃高温，同时要求±0.05℃精度，帮我选型。

- 评级：**良好**
- 评语：正确识别 600℃与 ±0.05℃的冲突，不虚构产品，并提供取消条件方案。
- 类别：`temperature_sensor`；普通过滤条件：2；OR 条件组：0；耗时：24.709 秒

根据现有产品资料，暂时没有产品能够同时满足以下要求：

- Operating Temperature Range 包含 600°C
- Accuracy 不超过 0.05K

你可以选择以下调整方案：
- 取消“±0.05℃精度”
- 取消“600℃高温”

### 22. 我要PT1000，给我推荐一个型号。

- 评级：**合格**
- 评语：用户要求推荐一个型号但信息不足，系统列出 306 款。
- 类别：`temperature_sensor`；普通过滤条件：2；OR 条件组：0；耗时：9.154 秒

根据现有产品资料，共有 306 款产品满足当前筛选要求。

| 产品名 | 订货号 | 匹配依据 |
| --- | --- | --- |
| P1K0.161.1E.A.040 | 150634 | Sensor Material: Platinum；Nominal Resistance: 1000 Ω |
| P1K0.161.1E.B.020 | 101010 | Sensor Material: Platinum；Nominal Resistance: 1000 Ω |
| P1K0.202.1E.B.120 | 101553 | Sensor Material: Platinum；Nominal Resistance: 1000 Ω |
| P1K0.308.1E.A.025 | 101324 | Sensor Material: Platinum；Nominal Resistance: 1000 Ω |
| P1K0.308.1E.B.035 | 101559 | Sensor Material: Platinum；Nominal Resistance: 1000 Ω |
| P1K0.102.4W.A.010 | 100303 | Sensor Material: Platinum；Nominal Resistance: 1000 Ω |
| P1K0.102.4W.B.010 | 100301 | Sensor Material: Platinum；Nominal Resistance: 1000 Ω |
| P1K0.102.4W.Y.010 | 100306 | Sensor Material: Platinum；Nominal Resistance: 1000 Ω |
| P1K0.161.4SW.A.010 | 100401 | Sensor Material: Platinum；Nominal Resistance: 1000 Ω |
| P1K0.161.4SW.B.010 | 100327 | Sensor Material: Platinum；Nominal Resistance: 1000 Ω |

当前展示前 10 款。

结果较多，你可以继续按以下参数缩小范围：
- Nominal Resistance：1000 Ω（306款）、[100, 500, 1000] Ω（109款）、[100, 500, 1000, 2000] Ω（72款）、[100, 500, 1000, 2000, 5000, 10000] Ω（28款）

### 23. 客户要求两线制PT1000、Class A、300mm PTFE引线、完全绝缘结构，并且能够耐环氧灌封，是否需要定制？

- 评级：**部分合格**
- 评语：两线制被错误映射为特定触点式 Connection Type，且没有正面判断 PTFE 引线、完全绝缘和耐环氧灌封是否需要定制。
- 类别：`temperature_sensor`；普通过滤条件：4；OR 条件组：1；耗时：32.315 秒

根据现有产品资料，暂时没有产品能够同时满足以下要求：

- Connection Type 等于 2P contacts, 100% Sn tin-coated, reflow solderable
- Wire Length 等于 300mm
- Sensor Material 等于 Platinum
- Nominal Resistance 等于 1000Ω
- Tolerance Class 等于 IEC 60751 F0.15 或 Tolerance Class 等于 IEC 60751 F0.1 或 Tolerance Class 等于 Class A 或 Tolerance Class 等于 F0.15 或 Tolerance Class 等于 F0.1 或 Tolerance Class 等于 F0.15 (class A) 或 Tolerance Class 等于 F0.1 (class Y)

你可以选择以下调整方案：
- 取消“两线制”
- 取消“300mm”
- 取消“Class A 或 Class A 或 Class A 或 Class A 或 Class A 或 Class A 或 Class A”
- 取消“PT1000”

### 24. 湿度传感器MK33的适用于什么场景

- 评级：**良好**
- 评语：准确定位 MK33，并给出极端环境、油中水分、探头集成和 SIL 触点版本等应用。
- 类别：`humidity_sensor`；普通过滤条件：1；OR 条件组：0；耗时：27.267 秒

湿度传感器MK33系列适用于以下场景：

- 高端测量任务以及具有挑战性的极端环境。
- 油类环境中的水分或湿度监测。
- 集成到检测探头和苛刻的测量组件中。
- 带有SIL触点的版本适用于要求使用SIL触点的测量组件。

### 25. 帮我找一款Tsic 输出信号为数字信号的温度传感器

- 评级：**良好**
- 评语：正确筛选 TSic 数字输出产品，给出 6 款具体型号与订货号。
- 类别：`temperature_sensor`；普通过滤条件：1；OR 条件组：0；耗时：14.982 秒

根据现有产品资料，共有 6 款产品满足当前筛选要求。

| 产品名 | 订货号 | 匹配依据 |
| --- | --- | --- |
| TSic 206 SOP-8 | 103482 | Output Signal Type: Analog Voltage; Ratiometric Voltage; Digital |
| TSic 306 SOP-8 | 103483 | Output Signal Type: Analog Voltage; Ratiometric Voltage; Digital |
| TSic 206 TO92 | 103494 | Output Signal Type: Analog Voltage; Ratiometric Voltage; Digital |
| TSic 306 TO92 | 103489 | Output Signal Type: Analog Voltage; Ratiometric Voltage; Digital |
| TSic 506F TO92 | 103490 | Output Signal Type: Digital |
| TSic 716 TO92 | 103493 | Output Signal Type: Digital |
