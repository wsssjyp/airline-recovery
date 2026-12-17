# 基于图神经网络与强化学习的航班智能调度系统

本项目旨在构建一个端到端的航班智能调度系统。该系统利用**图神经网络 (GNN)** 来理解复杂的机场网络结构和动态的流量、天气信息，并结合**深度强化学习 (DRL)** 算法（如PPO、DQN）来训练一个智能体（Agent），使其能够在机场容量受限、天气恶劣等突发情况下，做出最优的航班延误、调度决策。

最终目标是最小化整体的延误成本和网络拥堵，同时最大化航班成功调度率。

## 项目特点

- **动态图建模**: 将全国核心机场网络构建为一个动态图（Dynamic Graph），节点代表机场，边代表航线。节点的属性（计划/实际交通流量）和边的属性（天气风险）都会随时间动态变化。
- **GNN特征提取**: 使用图神经网络模型（如GCN, GAT-style MPNN）作为强化学习智能体的“眼睛”，使其能够从复杂的网络拓扑和时变特征中提取高层次的、有意义的表示。
- **强化学习决策**: 将航班调度问题建模为一个序列决策过程。智能体在每个时间点观察网络状态，并为积压的航班决定是“立即调度”还是“等待更优时机”。
- **端到端流水线**: 提供了从原始数据处理、动态图构建、模型训练到最终评估与可视化的完整Python流水线 (`flight_pipeline.py`)。
- **模块化设计**: 代码结构清晰，分为数据处理、环境定义 (`env_flight.py`)、模型训练 (`train_flight.py`)、推理 (`test.py`) 和评估 (`evaluate.py`) 等多个模块，易于理解和扩展。

## 项目结构概览

```
.
├── Data/                      # 存放所有数据
│   ├── raw/                   # 原始数据
│   │   ├── 航班运行数据.xlsx
│   │   ├── filled_weather_data_zhuanhuan.csv
│   │   └── airports.csv
│   └── proc/                  # 预处理后的数据 (由代码自动生成)
│       ├── dynamic_flight_network.pkl
│       ├── filtered_flights.csv
│       ├── airports.csv
│       ├── routes.csv
│       └── ...
├── ppo_gnn/                   # 核心代码模块
│   ├── __init__.py
│   ├── env_flight.py          # 自定义Gym强化学习环境
│   └── train_flight.py        # 包含模型、训练和评估逻辑
├── results/                   # 存放所有运行结果
│   ├── analysis/              # 存放最终分析所需的CSV文件
│   ├── logs/                  # 训练日志
│   ├── models/                # 保存的训练好的模型 (.zip)
│   ├── schedules/             # 评估时生成的调度计划
│   └── tables/                # 聚合后的结果表格
├── flight_pipeline.py         # 主流水线脚本 
├── test.py                    # 用于对已保存模型进行单次推理的脚本
├── evaluate.py                # (可选) 用于对调度结果进行可视化分析的脚本
└── README.md                  
```

## 环境要求

本项目基于Python 3.9+，并依赖以下核心库。建议使用 `pip` 或 `conda` 进行安装：

```bash
pip install pandas networkx numpy scipy geopy tqdm
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu118
pip install torch-geometric
pip install gymnasium
pip install stable-baselines3[extra]
pip install matplotlib seaborn
pip install openpyxl # 用于读取 .xlsx 文件
```

**注意**: PyTorch的安装命令可能因您的CUDA版本而异，请参考[PyTorch官网](https://pytorch.org/)获取最适合您系统的命令。

## 使用指南

### 步骤 1: 准备原始数据

将您的原始数据文件放入 `Data/raw/` 文件夹中。请确保文件名与 `flight_pipeline.py` 脚本顶部的配置变量一致：

- `航班运行数据.xlsx`: 包含详细航班记录的主数据文件。
- `filled_weather_data_zhuanhuan.csv`: 处理后的天气预报数据。
- `airports.csv`: 包含机场ICAO码及其经纬度信息。

### 步骤 2: 运行主流水线

整个项目可以通过运行 `flight_pipeline.py` 脚本来启动。它会自动执行所有必要的步骤。

```bash
python flight_pipeline.py
```

该脚本将会：

1. **检查数据**: 确认原始数据文件是否存在。
2. **构建动态图**: 如果 `Data/proc/dynamic_flight_network.pkl` 不存在，脚本会自动进行数据预处理，包括计算每个机场的流量时间序列、评估航线的天气风险，并最终构建和保存动态图。
3. **筛选航班数据**: 生成与图中机场网络一致的 `filtered_flights.csv`，供后续训练使用。
4. **开始训练**: 循环遍历在 `METHODS` 列表中定义的算法（例如 `"dqn_gnn"`）和在 `SEEDS` 列表中定义的随机种子，启动训练过程。
5. **保存结果**: 训练好的模型会保存在 `results/models/`，训练日志在 `results/logs/`，评估生成的调度方案在 `results/schedules/`。
6. **聚合与报告**: 所有训练和评估完成后，脚本会生成一个总结性的性能对比表格，并保存在 `results/tables/`。

### 步骤 3: 进行单次推理与分析

当您有了一个训练好的模型（例如 `results/models/dqn_gnn_99.zip`），您可以使用 `test.py` 脚本来针对一个特定的场景进行推理。

1. **配置场景**: 打开 `test.py` 并修改 `main` 函数块中的 `MODEL_PATH` 和 `scenario_to_test` 字典。
   
   ```python
   # in test.py
   MODEL_PATH = "results/models/dqn_gnn_99.zip" 
   scenario_to_test = {
       'closed_airport': 'ZGGG',
       'start_time': '2025-05-21 16:00:00',
       'end_time': '2025-05-21 18:00:00'
   }
   ```

2. **运行推理**:
   
   ```bash
   python test.py
   ```
   
   脚本会加载模型，设置您定义的场景，运行完整的调度过程，并将最终生成的调度计划保存到 `results/analysis/schedule.csv`。

### 步骤 4 (可选): 可视化评估

运行 `evaluate.py` 脚本可以将 `test.py` 生成的调度计划应用到历史数据上，并生成一个直观的对比图，展示AI调度前后的机场流量变化。

```bash
python evaluate.py
```

这会生成一个图表，帮助您评估AI调度策略在疏解拥堵方面的实际效果。

## 优化后的 DQN-GNN 用法

训练入口已经改为模块化 CLI，路径不再依赖当前工作目录：

```bash
cd src/server/DQNGNNFlightRecovery

python -m ppo_gnn.train_flight \
  --graph Data/proc/dynamic_flight_network_2025-05-21.pkl \
  --eval-graph Data/proc/dynamic_flight_network_2025-05-23.pkl \
  --flights Data/proc/filtered_flights.csv \
  --seed 99 \
  --timesteps 8000
```

训练时默认启用边天气特征；如果要加载旧版不带边特征的 checkpoint，可以加
`--legacy-no-edge-features`。训练默认使用 `observation_version=2` 的队列延误特征；
加载旧 checkpoint 推理时 `scheduling_test.py` 仍默认 `observation_version=1`，新模型推理需显式传
`--observation_version 2`。多日期训练可以给 `--graph` 和 `--eval-graph` 传入多个图路径。

单场景推理：

```bash
python scheduling_test.py \
  --airport ZGGG \
  --start "2025-05-21 16:00:00" \
  --end "2025-05-21 18:00:00" \
  --model_path results/models/dqn_gnn_99.zip
```

评估结果汇总：

```bash
python analyze_results.py --results-folder results/logs
```

## 核心模块详解

- **`flight_pipeline.py`**: 整个项目的总控制器。它编排了从数据处理到模型训练和结果聚合的全过程。是项目的主要入口点。
- **`ppo_gnn/env_flight.py`**: 定义了 `FlightSchedulerEnv` 类，这是我们自定义的强化学习环境。它遵循 `gymnasium` (前身为Gym) 接口，负责管理航班积压队列、处理智能体的动作（调度/等待）、计算奖励，并生成下一个状态的观测。
- **`ppo_gnn/train_flight.py`**: 包含了模型定义、训练和评估的核心逻辑。
  - **GCNExtractor**: 定义了各种GNN特征提取器，它们是 `stable-baselines3` 模型的策略网络的一部分，负责处理图结构的输入。
  - **`train_ppo_gnn_real` / `train_ppo_real`**: 具体的训练函数，负责初始化模型、调用 `.learn()` 方法进行训练，并保存结果。
  - **`evaluate_policy`**: 评估函数，用于在训练结束后测试模型的性能，并计算延误、拥堵等关键指标。
- **`zggg_analysis_advanced.py` (辅助脚本)**: 一个用于对原始`flight.csv`数据进行深度分析的脚本，它实现了更精确的、考虑提前起飞的**累积延误**计算逻辑，并提供了强大的可视化功能。可以帮助您在训练模型前深入理解数据。
