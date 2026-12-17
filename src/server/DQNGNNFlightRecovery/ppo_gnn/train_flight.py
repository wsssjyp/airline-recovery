import time, pickle
import argparse
import torch
import torch.nn as nn
import torch.nn.functional as F
import pathlib
import numpy as np
import pandas as pd
import gymnasium as gym
from typing import Dict, List, Optional, Sequence
from stable_baselines3.common.monitor import Monitor
import os
from stable_baselines3.common.env_util import make_vec_env


# Resolve paths relative to this package so training is cwd-independent.
MODULE_DIR = pathlib.Path(__file__).resolve().parent
MODULE_ROOT = MODULE_DIR.parent
LOG_DIR = MODULE_ROOT / "logs"
RESULT_DIR = MODULE_ROOT / "results"
MODEL_DIR = RESULT_DIR / "models"
SCHEDULE_DIR = RESULT_DIR / "schedules"
for directory in (LOG_DIR, RESULT_DIR, MODEL_DIR, SCHEDULE_DIR):
    directory.mkdir(parents=True, exist_ok=True)
from stable_baselines3 import DQN
from stable_baselines3.common.vec_env import DummyVecEnv
from stable_baselines3.common.torch_layers import BaseFeaturesExtractor
from stable_baselines3.common.callbacks import EvalCallback
from .env_flight import FlightSchedulerEnv  

device = "cuda" if torch.cuda.is_available() else "cpu"

# ========== EXTRACTEUR GNN ==========
class GCNExtractor(BaseFeaturesExtractor):
    """
    一个能正确处理 Dict observation space 的 GCN 特征提取器。
    它只处理观测字典中的 'nodes' 部分。
    """
    def __init__(self, observation_space: gym.spaces.Dict, features_dim: int = 128, edge_index=None):
        # observation_space 现在是一个 spaces.Dict
        # 我们需要告诉父类 features_dim 是多少
        super().__init__(observation_space, features_dim)
        
        assert edge_index is not None, "edge_index cannot be None"
        self.register_buffer('edge_index', edge_index)

        # --- 1. 从 Dict 空间中提取我们关心的 'nodes' 部分的形状 ---
        node_observation_space = observation_space.spaces['nodes']
        if not isinstance(node_observation_space, gym.spaces.Box):
            raise ValueError("Observation space's 'nodes' key must be a Box space.")
        
        # 从 Box 空间的形状 [N, F] 中获取节点数和特征数
        self.nb_nodes, self.in_feats = node_observation_space.shape
        #print(f"[GCNExtractor] Initialized for Dict space:")
        #print(f"  - Nodes (N): {self.nb_nodes}")
        #print(f"  - Features per node (F): {self.in_feats}")

        # --- 2. 定义网络层 (这部分保持不变) ---
        from torch_geometric.nn import GCNConv
        self.conv1 = GCNConv(self.in_feats, 64)
        self.conv2 = GCNConv(64, 64)
        self.conv3 = GCNConv(64, 64)
        self.lin = nn.Linear(64, features_dim)
        self.dropout = nn.Dropout(0.1)

    def forward(self, observations: Dict[str, torch.Tensor]) -> torch.Tensor:
        """
        接收一个观测字典，并从中提取 'nodes' 特征进行处理。
        """
        # <<< 关键修正：从字典中按键提取节点特征张量 >>>
        # observations 是一个字典, e.g., {'nodes': tensor, 'edges': tensor}
        # 我们只关心 'nodes'
        node_observations = observations['nodes']
        
        # node_observations 的形状已经是 [batch_size, num_nodes, num_features]
        # 例如: [64, 50, 4]
        batch_size = node_observations.shape[0]
        
        # --- 后续的批量处理逻辑与我们之前最终修正的版本完全相同 ---
        
        # 1. Stack for batch processing: [B, N, F] -> [B*N, F]
        x_stacked = node_observations.view(-1, self.in_feats)
        
        # 2. Build batch edge_index
        edge_indices = [self.edge_index + i * self.nb_nodes for i in range(batch_size)]
        batch_edge_index = torch.cat(edge_indices, dim=1)
        
        # 3. GCN convolutions
        h = F.relu(self.conv1(x_stacked, batch_edge_index))
        h = self.dropout(h)
        h = F.relu(self.conv2(h, batch_edge_index))
        h = self.dropout(h)
        h = F.relu(self.conv3(h, batch_edge_index))

        # 4. Un-stack and pool: [B*N, C] -> [B, N, C] -> [B, C]
        h_unstacked = h.view(batch_size, self.nb_nodes, -1)
        h_pooled = h_unstacked.mean(dim=1)
        
        # 5. Final linear layer
        return self.lin(h_pooled)

class GCNExtractor_MPNN(BaseFeaturesExtractor):
    """
    一个受MPNN启发的、使用GRU进行状态更新的特征提取器。
    """
    def __init__(self, observation_space, features_dim=128, edge_index=None, hparams=None):
        # observation_space 现在是 spaces.Dict，而不是 spaces.Box
        # 所以我们先用 super().__init__ 调用父类构造函数
        super().__init__(observation_space, features_dim)
        
        assert edge_index is not None, "edge_index cannot be None"
        assert hparams is not None, "hparams dictionary is required"
        self.register_buffer('edge_index', edge_index)
        
        # 从 hparams 字典获取超参数
        self.T = hparams.get('T', 4) 
        self.link_state_dim = hparams.get('link_state_dim', 64)

        # --- 1. 定义网络层 ---
        
        # 我们不再访问 observation_space.shape
        # 而是通过键 'nodes' 访问内部的 Box 空间，然后获取其形状
        node_observation_space = observation_space.spaces['nodes']
        self.nb_nodes, self.in_feats = node_observation_space.shape

        # a. 初始节点嵌入层
        self.embedding_layer = nn.Linear(self.in_feats, self.link_state_dim)

        # b. Message 函数
        self.message_net = nn.Sequential(
            nn.Linear(2 * self.link_state_dim, self.link_state_dim),
            nn.ReLU(),
            nn.Linear(self.link_state_dim, self.link_state_dim)
        )
        
        # c. Update 函数
        self.update_net = nn.GRUCell(self.link_state_dim, self.link_state_dim)

        # d. Readout 函数
        self.final_lin = nn.Linear(self.link_state_dim, features_dim)
        
    def forward(self, observations: torch.Tensor) -> torch.Tensor:
        # observations 不再是一个扁平的 Tensor，而是一个字典
        node_obs = observations['nodes']
        # edge_obs = observations['edges']

        batch_size = node_obs.shape[0]
        
        x_reshaped = node_obs
        
        # --- 2. 前向传播 ---

        # a. 初始化节点隐藏状态
        link_state = self.embedding_layer(x_reshaped)
        
        # b. 消息传递循环
        for _ in range(self.T):
            link_state_flat = link_state.view(-1, self.link_state_dim)
            
            edge_indices = [self.edge_index + i * self.nb_nodes for i in range(batch_size)]
            batch_edge_index = torch.cat(edge_indices, dim=1)
            
            row, col = batch_edge_index
            h_i = link_state_flat[col]
            h_j = link_state_flat[row]
            edge_features = torch.cat([h_i, h_j], dim=1)
            
            messages = self.message_net(edge_features)
            
            aggregated_messages = torch.zeros_like(link_state_flat).scatter_add_(0, col.unsqueeze(1).expand_as(messages), messages)
            
            link_state_flat = self.update_net(aggregated_messages, link_state_flat)
            
            link_state = link_state_flat.view(batch_size, self.nb_nodes, -1)
            
        # c. 池化
        graph_embedding = link_state.mean(dim=1)
        
        # d. 通过最后的线性层
        return self.final_lin(graph_embedding)
    
class GCNExtractor_MPNN_Attention(BaseFeaturesExtractor): 
    """
    一个加入了注意力机制的、受MPNN启发的特征提取器 (GAT风格)。
    """
    def __init__(
        self,
        observation_space,
        features_dim=128,
        edge_index=None,
        hparams=None,
        use_edge_features: bool = False,
    ):
        super().__init__(observation_space, features_dim)
        
        assert edge_index is not None, "edge_index cannot be None"
        assert hparams is not None, "hparams dictionary is required"
        self.register_buffer('edge_index', edge_index)
        self.use_edge_features = bool(use_edge_features)
        
        self.T = hparams.get('T', 4) 
        self.link_state_dim = hparams.get('link_state_dim', 64)

        node_observation_space = observation_space.spaces['nodes']
        self.nb_nodes, self.in_feats = node_observation_space.shape

        # --- 1. 定义网络层---
        self.embedding_layer = nn.Linear(self.in_feats, self.link_state_dim)
        edge_input_dim = 2 * self.link_state_dim + (1 if self.use_edge_features else 0)
        self.message_net = nn.Sequential(
            nn.Linear(edge_input_dim, self.link_state_dim),
            nn.ReLU(),
            nn.Linear(self.link_state_dim, self.link_state_dim)
        )
        self.update_net = nn.GRUCell(self.link_state_dim, self.link_state_dim)
        self.final_lin = nn.Linear(self.link_state_dim, features_dim)

        # 这个网络接收拼接后的两个节点特征，输出一个代表“重要性”的标量
        self.attention_net = nn.Sequential(
            nn.Linear(edge_input_dim, self.link_state_dim // 2),
            nn.LeakyReLU(),
            nn.Linear(self.link_state_dim // 2, 1)
        )
        # ==================================
        
    def forward(self, observations: torch.Tensor) -> torch.Tensor:
        node_obs = observations['nodes']
        edge_obs = observations.get('edges') if self.use_edge_features else None
        batch_size = node_obs.shape[0]
        x_reshaped = node_obs
        
        link_state = self.embedding_layer(x_reshaped)
        
        for _ in range(self.T):
            link_state_flat = link_state.view(-1, self.link_state_dim)
            
            edge_indices = [self.edge_index + i * self.nb_nodes for i in range(batch_size)]
            batch_edge_index = torch.cat(edge_indices, dim=1)
            
            row, col = batch_edge_index # row是源节点(j), col是目标节点(i)
            
            # --- a. 创建消息 ---
            h_i = link_state_flat[col]
            h_j = link_state_flat[row]
            edge_features = torch.cat([h_i, h_j], dim=1)
            if self.use_edge_features:
                if edge_obs is None:
                    raise ValueError("use_edge_features=True requires observations['edges']")
                # edge_obs: [B, N, N]. The same fixed edge_index is used for
                # every graph batch; the matrix contribution is zero when an
                # edge is absent in a particular graph.
                # `row/col` below are offset by the batch index, so index the
                # observation matrix with the original per-graph edge_index.
                edge_values = edge_obs[:, self.edge_index[0], self.edge_index[1]]
                edge_values = edge_values.reshape(-1, 1)
                edge_features = torch.cat([edge_features, edge_values], dim=-1)
            messages = self.message_net(edge_features)
            
            # 1. 计算原始的、未归一化的注意力分数 (e_ij)
            attention_logits = self.attention_net(edge_features).squeeze(-1)
            
            # 2. 对注意力分数进行归一化 
            # The replay policy only needs a scalar softmax per destination.
            # Keep PyG's dataset/transformer imports off the inference path.
            maxima = attention_logits.new_zeros(link_state_flat.size(0))
            maxima.scatter_reduce_(0, col, attention_logits.detach(), reduce="amax", include_self=False)
            exp = (attention_logits - maxima[col]).exp()
            totals = torch.zeros_like(maxima).scatter_add_(0, col, exp)
            attention_weights = exp / (totals[col] + 1e-16)
            
            # 3. 将注意力权重应用到消息上
            #     unsqueeze(-1) 是为了让权重能和消息进行广播乘法
            weighted_messages = messages * attention_weights.unsqueeze(-1)
            
            # --- b. 聚合加权后的消息 ---
            aggregated_messages = torch.zeros_like(link_state_flat).scatter_add_(0, col.unsqueeze(1).expand_as(weighted_messages), weighted_messages)
            
            # ============================================
            
            # --- c. 更新节点状态  ---
            link_state_flat = self.update_net(aggregated_messages, link_state_flat)
            link_state = link_state_flat.view(batch_size, self.nb_nodes, -1)
            
        graph_embedding = link_state.mean(dim=1)
        return self.final_lin(graph_embedding)
# ========== TRAINING DQN-GNN ==========

def _load_graph(graph_path: str):
    with open(graph_path, "rb") as f:
        return pickle.load(f)


def _as_path_list(paths) -> list:
    if isinstance(paths, (str, pathlib.Path)):
        return [paths]
    return list(paths)


def _build_edge_index(graphs) -> torch.Tensor:
    """Build a union edge_index while preserving the first graph's node order."""
    graphs = _as_path_list(graphs)
    base_nodes = list(graphs[0].nodes())
    airport_to_idx = {name: i for i, name in enumerate(base_nodes)}
    if len(set(base_nodes)) != len(base_nodes):
        raise ValueError("Graph contains duplicate node names")

    edges = set()
    for graph in graphs:
        if set(graph.nodes()) != set(base_nodes):
            raise ValueError("All graph variants must contain the same airports")
        for u, v in graph.edges():
            i, j = airport_to_idx[u], airport_to_idx[v]
            edges.add((i, j))
            edges.add((j, i))

    if not edges:
        return torch.empty((2, 0), dtype=torch.long)
    rows = list(edges)
    return torch.tensor(rows, dtype=torch.long).t().contiguous()


def train_dqn_gnn_real(
    graph_path: str,
    flights_data_path: str,
    seed: int,
    total_timesteps: int = 8_000,
    eval_graph_paths: Optional[Sequence[str]] = None,
    use_edge_features: bool = True,
    eval_freq: int = 5_000,
    n_eval_episodes: int = 5,
    observation_version: int = 2,
    learning_starts: int = 1_000,
    buffer_size: int = 10_000,
) -> dict:
    """Train a DQN policy with the graph message-passing extractor.

    `graph_path` may be one graph or a sequence of graphs. When several graphs
    are supplied, each environment reset samples one graph variant, which makes
    it possible to train on several dates without changing the observation
    shape. Evaluation can use a disjoint list of graph paths.
    """
    graph_paths = _as_path_list(graph_path)
    graphs = [_load_graph(p) for p in graph_paths]

    all_flights_df = pd.read_csv(flights_data_path)
    all_flights_df["计划离港时间"] = pd.to_datetime(
        all_flights_df["计划离港时间"], errors="coerce"
    )
    all_flights_df["计划到港时间"] = pd.to_datetime(
        all_flights_df["计划到港时间"], errors="coerce"
    )

    eval_paths = _as_path_list(eval_graph_paths) if eval_graph_paths else graph_paths
    eval_graphs = [_load_graph(p) for p in eval_paths]

    graph_variants = [(g, all_flights_df) for g in graphs]
    eval_variants = [(g, all_flights_df) for g in eval_graphs]

    print(
        f"Training DQN-GNN for {total_timesteps} environment steps "
        f"on {len(graphs)} train graph(s), seed={seed}..."
    )

    env_kwargs = {
        "dynamic_graph": graphs[0],
        "all_flights_df": all_flights_df,
        "seed": seed,
        "graph_variants": graph_variants if len(graph_variants) > 1 else None,
        "observation_version": observation_version,
    }
    env = make_vec_env(
        FlightSchedulerEnv,
        n_envs=1,
        env_kwargs=env_kwargs,
        vec_env_cls=DummyVecEnv,
        monitor_dir=str(LOG_DIR / "train"),
    )

    eval_env_kwargs = {
        "dynamic_graph": eval_graphs[0],
        "all_flights_df": all_flights_df,
        "seed": seed + 100,
        "graph_variants": eval_variants if len(eval_variants) > 1 else None,
        "observation_version": observation_version,
    }
    eval_env = make_vec_env(
        FlightSchedulerEnv,
        n_envs=1,
        env_kwargs=eval_env_kwargs,
        vec_env_cls=DummyVecEnv,
        monitor_dir=str(LOG_DIR / "eval"),
    )

    best_model_dir = MODEL_DIR / f"best_model_dqn_gnn_{seed}"
    best_model_dir.mkdir(parents=True, exist_ok=True)
    eval_callback = EvalCallback(
        eval_env,
        best_model_save_path=str(best_model_dir),
        log_path=str(MODEL_DIR),
        eval_freq=eval_freq,
        n_eval_episodes=n_eval_episodes,
        deterministic=True,
        render=False,
    )

    edge_index = _build_edge_index(graphs + eval_graphs)
    print(
        f"Graph structure: {edge_index.shape[1]} directed edges, "
        f"{graphs[0].number_of_nodes()} nodes."
    )

    hparams_mpnn = {"T": 5, "link_state_dim": 64}
    policy_kwargs = dict(
        features_extractor_class=GCNExtractor_MPNN_Attention,
        features_extractor_kwargs=dict(
            edge_index=edge_index,
            features_dim=128,
            hparams=hparams_mpnn,
            use_edge_features=use_edge_features,
        ),
    )

    model = DQN(
        "MultiInputPolicy",
        env,
        policy_kwargs=policy_kwargs,
        seed=seed,
        learning_rate=1e-4,
        buffer_size=buffer_size,
        learning_starts=learning_starts,
        batch_size=64,
        train_freq=(1, "episode"),
        gradient_steps=-1,
        target_update_interval=500,
        device=device,
        exploration_fraction=0.8,
        exploration_final_eps=0.1,
    )

    total_params = sum(p.numel() for p in model.policy.parameters())
    print(f"Model total number of parameters: {total_params}")

    t0 = time.perf_counter()
    model.learn(total_timesteps=total_timesteps, callback=eval_callback)
    elapsed = time.perf_counter() - t0

    model_path = MODEL_DIR / f"dqn_gnn_{seed}.zip"
    model.save(model_path)
    print(f"Model saved to: {model_path}")

    best_model_path = best_model_dir / "best_model.zip"
    evaluation_model = model
    if best_model_path.exists():
        try:
            evaluation_model = DQN.load(best_model_path, device=device)
            print(f"Loaded best model from: {best_model_path}")
        except Exception as exc:
            print(f"Could not load best model, using final model: {exc}")

    metrics = evaluate_policy(
        evaluation_model,
        dynamic_graph=eval_graphs[0],
        all_flights_df=all_flights_df,
        seed=seed,
        method="dqn_gnn",
        n_test=n_eval_episodes,
        graph_variants=eval_variants,
        observation_version=observation_version,
    )
    metrics["time"] = elapsed
    metrics["timesteps"] = total_timesteps

    print(f"DQN-GNN training completed in {elapsed:.1f}s")
    return metrics


def evaluate_policy(
    model,
    dynamic_graph=None,
    all_flights_df=None,
    seed: int = 0,
    method: str = "dqn_gnn",
    n_test: int = 5,
    scenarios: Optional[Sequence[dict]] = None,
    graph_variants: Optional[Sequence[tuple]] = None,
    observation_version: int = 2,
):
    """Evaluate a policy and count unhandled backlog as failures."""
    print(f"Evaluating flight scheduling policy with {n_test} test episodes...")

    acc = {
        "total_delay": 0.0,
        "total_congestion_cost": 0.0,
        "total_weather_cost": 0.0,
        "rescheduled_flights": 0,
        "failed_schedules": 0,
        "unhandled_flights": 0,
    }
    all_schedules = []

    for episode in range(n_test):
        if graph_variants:
            graph, flights = graph_variants[episode % len(graph_variants)]
        else:
            graph, flights = dynamic_graph, all_flights_df

        scenario = scenarios[episode] if scenarios and episode < len(scenarios) else None
        env_creator = lambda g=graph, f=flights, s=scenario, e=episode: FlightSchedulerEnv(
            g,
            f,
            seed=seed + e,
            initial_scenario=s,
            observation_version=observation_version,
        )
        eval_vec_env = make_vec_env(env_creator, n_envs=1, vec_env_cls=DummyVecEnv)

        obs = eval_vec_env.reset()
        raw_env = eval_vec_env.envs[0].unwrapped
        episode_schedule = []
        episode_delay = 0.0
        episode_congestion = 0.0
        episode_weather = 0.0

        done = [False]
        while not done[0]:
            if raw_env.backlog_flights.empty:
                break

            action, _ = model.predict(obs, deterministic=True)
            obs, reward, done, info = eval_vec_env.step(action)
            info_dict = info[0]

            episode_delay += info_dict.get("delay_cost", 0.0)
            episode_congestion += info_dict.get("congestion_cost", 0.0)
            episode_weather += info_dict.get("weather_cost", 0.0)
            schedule_info = info_dict.get("schedule_info", {})

            if info_dict.get("schedule_failed", False):
                acc["failed_schedules"] += 1
            elif schedule_info:
                acc["rescheduled_flights"] += 1
                episode_schedule.append(schedule_info)

        # Any flight still in the queue when the episode ends is a failure,
        # even if the environment did not explicitly emit schedule_failed.
        unhandled = len(raw_env.backlog_flights)
        acc["unhandled_flights"] += unhandled
        acc["failed_schedules"] += unhandled

        all_schedules.append(episode_schedule)
        acc["total_delay"] += episode_delay
        acc["total_congestion_cost"] += episode_congestion
        acc["total_weather_cost"] += episode_weather
        eval_vec_env.close()

    for key in ("total_delay", "total_congestion_cost", "total_weather_cost"):
        acc[key] /= max(1, n_test)

    schedules_file = SCHEDULE_DIR / f"schedules_{method}_seed{seed}.pkl"
    with open(schedules_file, "wb") as f:
        pickle.dump(all_schedules, f)

    completed = acc["rescheduled_flights"]
    attempted_or_unhandled = completed + acc["failed_schedules"]
    final_metrics = {
        "delay": acc["total_delay"],
        "congestion": acc["total_congestion_cost"],
        "weather": acc["total_weather_cost"],
        "success_rate": completed / (attempted_or_unhandled + 1e-9),
        "unhandled_flights": acc["unhandled_flights"],
        "rescheduled_flights": completed,
        "failed_schedules": acc["failed_schedules"],
    }

    print(
        "Evaluation results: "
        f"Avg Total Delay={final_metrics['delay']:.2f} hours, "
        f"Avg Congestion Cost={final_metrics['congestion']:.2f}, "
        f"Avg Weather Cost={final_metrics['weather']:.2f}, "
        f"Rescheduled={completed}, Failed={acc['failed_schedules']}, "
        f"Unhandled={acc['unhandled_flights']}, "
        f"Success={final_metrics['success_rate']:.3f}"
    )
    return final_metrics


def _build_cli_parser():
    parser = argparse.ArgumentParser(description="Train DQN-GNN flight recovery policy")
    parser.add_argument("--graph", nargs="+", required=True, help="One or more training graph paths")
    parser.add_argument("--eval-graph", nargs="+", default=None, help="Optional validation/test graph paths")
    parser.add_argument("--flights", required=True, help="Filtered flight CSV")
    parser.add_argument("--seed", type=int, default=99)
    parser.add_argument("--timesteps", type=int, default=8_000)
    parser.add_argument("--eval-freq", type=int, default=5_000)
    parser.add_argument("--eval-episodes", type=int, default=5)
    parser.add_argument("--learning-starts", type=int, default=1_000)
    parser.add_argument("--buffer-size", type=int, default=10_000)
    parser.add_argument("--legacy-no-edge-features", action="store_true")
    return parser


if __name__ == "__main__":
    args = _build_cli_parser().parse_args()
    result = train_dqn_gnn_real(
        graph_path=args.graph,
        flights_data_path=args.flights,
        seed=args.seed,
        total_timesteps=args.timesteps,
        eval_graph_paths=args.eval_graph,
        use_edge_features=not args.legacy_no_edge_features,
        eval_freq=args.eval_freq,
        n_eval_episodes=args.eval_episodes,
        learning_starts=args.learning_starts,
        buffer_size=args.buffer_size,
    )
    print(result)
