import gymnasium as gym
from gymnasium import spaces
import numpy as np
import pandas as pd
import networkx as nx
from typing import Dict, Any, Optional

# <<< 根据当前时间从动态图中提取静态快照 >>>
def get_graph_snapshot(dynamic_graph, time_key):
    """从包含时间序列属性的图中，提取特定时间点的静态属性图。"""
    g_snapshot = nx.Graph()
    
    # 复制节点和它们的静态/动态属性
    for node, data in dynamic_graph.nodes(data=True):
        node_attrs = {'pos': data.get('pos'), 'capacity': data.get('capacity')}
        # 提取该时间点的流量数据
        node_attrs['dep_traffic'] = data.get('departure_traffic', {}).get(time_key, 0)
        node_attrs['arr_traffic'] = data.get('arrival_traffic', {}).get(time_key, 0)
        g_snapshot.add_node(node, **node_attrs)
        
    # 复制边和它们的静态/动态属性
    for u, v, data in dynamic_graph.edges(data=True):
        edge_attrs = {'distance': data.get('distance')}
        # 提取该时间点的风险数据
        edge_attrs['weather_risk'] = data.get('weather_risk', {}).get(time_key, 0)
        g_snapshot.add_edge(u, v, **edge_attrs)
        
    return g_snapshot


def _ensure_capacity(dynamic_graph):
    """Add a conservative capacity attribute to legacy graph pickles."""
    for _, data in dynamic_graph.nodes(data=True):
        if "capacity" in data:
            continue
        departure = pd.Series(list(data.get("departure_traffic", {}).values()))
        arrival = pd.Series(list(data.get("arrival_traffic", {}).values()))
        demand = departure.add(arrival, fill_value=0)
        positive = demand[demand > 0]
        data["capacity"] = (
            float(max(10.0, np.ceil(positive.quantile(0.9))))
            if not positive.empty
            else 10.0
        )


class FlightSchedulerEnv(gym.Env):
    metadata = {"render_modes": []}

    def __init__(
        self,
        dynamic_graph: nx.Graph,
        all_flights_df: pd.DataFrame,
        seed: int = 0,
        initial_scenario: Optional[Dict] = None,
        graph_variants: Optional[list] = None,
        observation_version: int = 1,
    ):
        super().__init__()
        self.rng = np.random.default_rng(seed)

        self.G_dynamic = dynamic_graph
        self.all_flights = all_flights_df
        # Each variant is (graph, flights). Graphs must share the same node
        # ordering and 48 half-hour snapshots; uses include multi-date training.
        self._graph_variants = graph_variants or []
        if observation_version not in (1, 2):
            raise ValueError("observation_version must be 1 or 2")
        self.observation_version = observation_version
        if self._graph_variants:
            first_graph, first_flights = self._graph_variants[0]
            self.G_dynamic = first_graph
            self.all_flights = first_flights
        _ensure_capacity(self.G_dynamic)
        for graph, _ in self._graph_variants:
            _ensure_capacity(graph)
        
        self.initial_scenario = initial_scenario
        # --- 时间相关设置 ---
        self.NUM_NODE_FEATURES = 5
        
        time_keys_from_graph = list(next(iter(dynamic_graph.nodes(data=True)))[1]['departure_traffic'].keys())
        
        self.time_slots = pd.to_datetime(time_keys_from_graph)
        
        # 使用统一的、无时区的字符串格式作为字典键
        self.time_slot_keys_str = [t.strftime('%Y-%m-%d %H:%M:%S') for t in self.time_slots]
        
        self.num_time_slots = len(self.time_slots)
        
        # --- 机场和索引映射 ---
        self.airports = list(self.G_dynamic.nodes)
        self.num_airports = len(self.airports)
        self.airport_to_idx = {name: i for i, name in enumerate(self.airports)}

        # --- 空间定义 ---
        self.action_space = spaces.Discrete(2) 
        self.observation_space = spaces.Dict({
            "nodes": spaces.Box(
                low=-np.inf, high=np.inf, 
                shape=(self.num_airports, self.NUM_NODE_FEATURES), 
                dtype=np.float32
            ),
            "edges": spaces.Box(
                low=0, high=np.inf,
                shape=(self.num_airports, self.num_airports), 
                dtype=np.float32
            )
        })
        
        # --- 环境状态变量 (在reset中初始化) ---
        self.backlog_flights: pd.DataFrame = pd.DataFrame()
        self.planning_board: Dict[str, Any] = {}
        self.current_time_idx: int = 0
        self.closed_airport: Optional[str] = None
        self.closure_start_time: Optional[pd.Timestamp] = None
        self.closure_end_time: Optional[pd.Timestamp] = None

    def reset(self, *, seed=None, options=None):
        if seed is not None:
            super().reset(seed=seed)
            self.rng = np.random.default_rng(seed)

        if self._graph_variants:
            variant_idx = int(self.rng.integers(0, len(self._graph_variants)))
            self.G_dynamic, self.all_flights = self._graph_variants[variant_idx]

        scenario_to_use = None
        if options is not None:
            scenario_to_use = options
        elif self.initial_scenario is not None:
            scenario_to_use = self.initial_scenario
            self.initial_scenario = None

        is_specific_scenario = (
            scenario_to_use is not None and
            isinstance(scenario_to_use, dict) and
            all(k in scenario_to_use for k in ["closed_airport", "start_time", "end_time"])
        )
        
        max_reset_attempts = 100
        for _ in range(max_reset_attempts):
            
            if is_specific_scenario:
                # 对于特定场景，参数是固定的，只设置一次
                self.closed_airport = scenario_to_use["closed_airport"]
                if self.closed_airport not in self.airports:
                    raise ValueError(f"Specified airport '{self.closed_airport}' not found in the graph.")
                self.closure_start_time = pd.to_datetime(scenario_to_use["start_time"])
                self.closure_end_time = pd.to_datetime(scenario_to_use["end_time"])
            else:
                # 对于随机场景，每次循环都可能需要重新生成
                self.closed_airport = "ZGGG"
                start_idx = self.rng.integers(14, 40)
                end_idx = start_idx + self.rng.integers(1, 4)
                self.closure_start_time = self.time_slots[start_idx]
                self.closure_end_time = self.time_slots[end_idx]

            origin = self.all_flights['计划起飞站四字码'] == self.closed_airport
            if is_specific_scenario and 'recovery_ids' in scenario_to_use:
                selected = self.all_flights['recovery_id'].isin(scenario_to_use['recovery_ids'])
            else:
                planned = self.all_flights['计划离港时间']
                selected = (planned >= self.closure_start_time) & (planned < self.closure_end_time)
            self.backlog_flights = self.all_flights[origin & selected].copy()
            
            if not self.backlog_flights.empty:
                self.backlog_flights = self.backlog_flights.sort_values(by='计划离港时间', kind='stable').reset_index(drop=True)
                break
            
            if is_specific_scenario:
                raise ValueError(
                    f"For the specified scenario (Airport: {self.closed_airport}, "
                    f"Time: {self.closure_start_time} to {self.closure_end_time}), "
                    f"no backlog flights were found. Please check your scenario parameters and flight data."
                )
                
        if self.backlog_flights.empty:
            raise RuntimeError(f"Could not find a valid scenario with backlog flights after {max_reset_attempts} attempts.")
            
        if is_specific_scenario:
            try:
                end_idx = next(i for i, t in enumerate(self.time_slots) if t >= self.closure_end_time)
            except StopIteration:
                end_idx = self.num_time_slots - 1
        else:
            # For random scenarios, end_idx is already defined from the loop
            pass
            
        self.planning_board = {}
        for ap_code, node_data in self.G_dynamic.nodes(data=True):
            self.planning_board[ap_code] = {
                'departure_traffic': node_data['departure_traffic'].copy(),
                'arrival_traffic': node_data['arrival_traffic'].copy()
            }
            
        bucketed = is_specific_scenario and 'recovery_ids' in scenario_to_use
        for _, flight in self.backlog_flights.iterrows():
            origin = flight['计划起飞站四字码']
            dest = flight['计划到达站四字码']
            try:
                # Graph counts are bucketed at half-hour boundaries.
                dep = flight['计划离港时间']
                arr = flight['计划到港时间']
                dep_key = (dep.floor('30min') if bucketed else dep).strftime('%Y-%m-%d %H:%M:%S')
                arr_key = None
                if pd.notna(arr):
                    arr_key = (arr.floor('30min') if bucketed else arr).strftime('%Y-%m-%d %H:%M:%S')

                
                if dep_key in self.planning_board[origin]['departure_traffic']:
                    if self.planning_board[origin]['departure_traffic'][dep_key] > 0:
                        self.planning_board[origin]['departure_traffic'][dep_key] -= 1
                
                if dest in self.planning_board and arr_key in self.planning_board[dest]['arrival_traffic']:
                    if self.planning_board[dest]['arrival_traffic'][arr_key] > 0:
                        self.planning_board[dest]['arrival_traffic'][arr_key] -= 1
            except KeyError:
                pass

        self.current_time_idx = end_idx
        return self._build_obs(), {}

    def step(self, action):
        if self.backlog_flights.empty:
            return self._build_obs(), 0, True, False, {}

        # 从积压队列中取出当前要处理的航班
        flight_to_schedule = self.backlog_flights.iloc[0]

        # =================================================================
        # --- 分支 A: 执行“立即调度” (Action == 0) ---
        # =================================================================
        if action == 0:
            
            # 1. 检查当前时间是否有效，如果无效则结束并给予巨大惩罚
            if self.current_time_idx >= self.num_time_slots:
                # 这种情况可能发生在：模型一直选择等待，直到时间耗尽，
                # 然后在最后一个无效的时间点上，它被迫选择了调度。
                self.backlog_flights = self.backlog_flights.iloc[1:] # 移除航班以推进循环
                info = {"schedule_failed": True, "error": "Attempted to schedule in an invalid time slot"}
                # 返回一个巨大的惩罚，并结束回合
                return self._build_obs(), -5000, True, False, info

            # 2. 从队列中正式移除这个航班
            self.backlog_flights = self.backlog_flights.iloc[1:]

            # 3. 计算所有成本
            new_departure_idx = self.current_time_idx
            origin_airport = flight_to_schedule['计划起飞站四字码']
            dest_airport = flight_to_schedule['计划到达站四字码']
            
            # a. 延误成本
            new_departure_time = self.time_slots[new_departure_idx]
            original_departure_time = flight_to_schedule['计划离港时间']
            delay_duration = new_departure_time - original_departure_time
            delay_hours = max(0, delay_duration.total_seconds() / 3600)
            delay_penalty = delay_hours * 25

            # b. 拥堵和天气成本
            origin_penalty, dest_penalty, weather_penalty = 0, 0, 0
            arrival_idx = -1
            try:
                dep_key = self.time_slot_keys_str[new_departure_idx]
                congestion_at_origin = self.planning_board[origin_airport]['departure_traffic'].get(dep_key, 0)
                origin_penalty = max(0, congestion_at_origin - self.G_dynamic.nodes[origin_airport].get('capacity', 10))**1.5 * 20

                distance = self.G_dynamic.edges[origin_airport, dest_airport]['distance']
                duration_slots = max(1, round(distance / 400))
                arrival_idx = new_departure_idx + int(duration_slots)

                if arrival_idx < self.num_time_slots:
                    arr_key = self.time_slot_keys_str[arrival_idx]
                    congestion_at_dest = self.planning_board[dest_airport]['arrival_traffic'].get(arr_key, 0)
                    dest_penalty = max(0, congestion_at_dest - self.G_dynamic.nodes[dest_airport].get('capacity', 10))**1.5 * 10
                else:
                    dest_penalty = 500
                    
                risk_series = self.G_dynamic.edges[origin_airport, dest_airport]['weather_risk']
                flight_keys = self.time_slot_keys_str[new_departure_idx : arrival_idx + 1]
                if flight_keys:
                    max_risk = max(risk_series.get(k, 0) for k in flight_keys)
                    weather_penalty = max_risk * 20
            except KeyError:
                weather_penalty = 200

            congestion_penalty = origin_penalty + dest_penalty
            reward = - (delay_penalty + congestion_penalty + weather_penalty)

            dep_key_str = self.time_slot_keys_str[new_departure_idx]
            self.planning_board[origin_airport]['departure_traffic'][dep_key_str] += 1
            if arrival_idx != -1 and arrival_idx < self.num_time_slots:
                arr_key_str = self.time_slot_keys_str[arrival_idx]
                self.planning_board[dest_airport]['arrival_traffic'][arr_key_str] += 1
            
            info = {
                "delay_cost": delay_hours,
                "congestion_cost": congestion_penalty,
                "weather_cost": weather_penalty,
                "schedule_info": {
                    "flight_id": str(flight_to_schedule.get('recovery_id', flight_to_schedule.get('唯一序列号', 'unknown'))),
                    "original_time": original_departure_time.isoformat(sep=' '),
                    "new_time": new_departure_time.isoformat(sep=' '),
                    "action": action
                }
            }

        # =================================================================
        # --- 分支 B: 执行“推迟决策” (Action == 1) ---
        # =================================================================
        elif action == 1:
            # 1. 计算等待惩罚
            wait_penalty = 1.0
            reward = -wait_penalty
            
            # 2. 将环境时间向前推进一个时间片
            self.current_time_idx += 1
            
            # 3. 构建专属的 info 字典
            info = {"decision_deferred": True}

        
        is_done = self.backlog_flights.empty or (self.current_time_idx >= self.num_time_slots - 1)
        
        if is_done:
            remaining_flights = len(self.backlog_flights)
            if remaining_flights > 0:
                penalty_per_unhandled_flight = 500
                time_ran_out_penalty = remaining_flights * penalty_per_unhandled_flight
                reward -= time_ran_out_penalty
                info['unhandled_flights_penalty'] = time_ran_out_penalty
            else:
                completion_bonus = 1000
                reward += completion_bonus
                info['completion_bonus'] = completion_bonus

        return self._build_obs(), reward, is_done, False, info

    def _build_obs(self):
        node_features = np.zeros((self.num_airports, self.NUM_NODE_FEATURES), dtype=np.float32)

        # Waiting on the final slot can advance current_time_idx to T; the
        # terminal observation must still be readable.
        current_idx = min(self.current_time_idx, self.num_time_slots - 1)
        next_idx = min(current_idx + 1, self.num_time_slots - 1)
        current_time_key = self.time_slot_keys_str[current_idx]
        next_time_key = self.time_slot_keys_str[next_idx]
        
        backlog_feature = len(self.backlog_flights) / 100.0
        time_feature = self.current_time_idx / self.num_time_slots
        if self.observation_version == 1 or self.backlog_flights.empty:
            queue_delay_feature = 0.0
        else:
            # Queue is sorted by planned departure, oldest first.
            planned = self.backlog_flights['计划离港时间'].iat[0]
            max_delay = (self.time_slots[current_idx] - planned).total_seconds() / 3600
            queue_delay_feature = float(
                np.nan_to_num(np.clip(max_delay / 12.0, 0.0, 1.0), nan=0.0)
            )

        for i, airport in enumerate(self.airports):
            current_traffic = (
                self.planning_board[airport]['arrival_traffic'].get(current_time_key, 0) +
                self.planning_board[airport]['departure_traffic'].get(current_time_key, 0)
            )
            node_features[i, 0] = current_traffic / 100.0 
            
            next_traffic = (
                self.planning_board[airport]['arrival_traffic'].get(next_time_key, 0) +
                self.planning_board[airport]['departure_traffic'].get(next_time_key, 0)
            )
            node_features[i, 1] = next_traffic / 100.0
            
            node_features[i, 2] = backlog_feature
            node_features[i, 3] = time_feature
            if self.observation_version == 1:
                # Keep old checkpoints readable without changing their input
                # semantics. New training uses observation_version=2.
                available_action_range = self.num_time_slots - self.current_time_idx - 1
                node_features[i, 4] = available_action_range / self.action_space.n
            else:
                # Same global queue signal for every airport, but this is more
                # informative than the old "remaining time / 2" feature.
                node_features[i, 4] = queue_delay_feature
                
        edge_features = np.zeros((self.num_airports, self.num_airports), dtype=np.float32)
        for u, v, data in self.G_dynamic.edges(data=True):
            u_idx, v_idx = self.airport_to_idx[u], self.airport_to_idx[v]
            risk_series = data.get('weather_risk', {})
            
            current_risk = risk_series.get(current_time_key, 0)
            
            edge_features[u_idx, v_idx] = current_risk
            edge_features[v_idx, u_idx] = current_risk
            
        return {"nodes": node_features, "edges": edge_features}
