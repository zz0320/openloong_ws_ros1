#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
状态机模块 - 管理采集器的生命周期

设计模式: State Pattern
优势: 明确的状态转换规则，避免非法操作和竞态条件
"""

from enum import Enum, auto
from typing import Callable, Dict, Set, Tuple, Any
import threading
from datetime import datetime
import rospy


class SamplerState(Enum):
    """采集器状态枚举"""
    IDLE = auto()              # 空闲状态
    RECORDING = auto()         # 正在录制
    STOPPING = auto()          # 正在停止
    POSTPROCESSING = auto()    # 后处理中


class SamplerStateMachine:
    """
    采集器状态机
    
    状态转换图:
    IDLE -> RECORDING -> STOPPING -> POSTPROCESSING -> IDLE
                             |                          ^
                             +-------------------------->
    """
    
    def __init__(self):
        """初始化状态机"""
        self.state = SamplerState.IDLE
        
        # 定义允许的状态转换
        self._transitions: Dict[SamplerState, Set[SamplerState]] = {
            SamplerState.IDLE: {SamplerState.RECORDING},
            SamplerState.RECORDING: {SamplerState.STOPPING},
            SamplerState.STOPPING: {SamplerState.IDLE, SamplerState.POSTPROCESSING},
            SamplerState.POSTPROCESSING: {SamplerState.IDLE}
        }
        
        # 状态进入和退出回调
        self._on_enter_callbacks: Dict[SamplerState, Callable] = {}
        self._on_exit_callbacks: Dict[SamplerState, Callable] = {}
        
        # 状态转换历史（用于调试）
        self._transition_history = []
        
        # 状态元数据（存储每个状态的额外信息）
        self._metadata: Dict[str, Any] = {}
        
        # 并发控制锁
        self._lock = threading.RLock()
    
    def can_transition(self, new_state: SamplerState) -> bool:
        """
        检查是否允许状态转换
        
        Args:
            new_state: 目标状态
        
        Returns:
            是否允许转换
        """
        return new_state in self._transitions.get(self.state, set())
    
    def transition(self, new_state: SamplerState, **kwargs) -> Tuple[SamplerState, SamplerState]:
        """
        执行状态转换（线程安全）
        
        Args:
            new_state: 目标状态
            **kwargs: 传递给回调的参数
        
        Returns:
            (旧状态, 新状态)
        
        Raises:
            ValueError: 不允许的状态转换
        """
        with self._lock:
            # 验证转换是否合法
            if not self.can_transition(new_state):
                error_msg = f"Invalid transition: {self.state.name} -> {new_state.name}"
                rospy.logerr(error_msg)
                raise ValueError(error_msg)
            
            old_state = self.state
            
            # 调用退出回调
            if old_state in self._on_exit_callbacks:
                try:
                    self._on_exit_callbacks[old_state](old_state, new_state, **kwargs)
                except Exception as e:
                    rospy.logerr(f"Exit callback error for {old_state.name}: {e}")
                    raise
            
            # 更新状态
            self.state = new_state
            
            # 记录转换历史
            self._transition_history.append({
                'from': old_state,
                'to': new_state,
                'timestamp': datetime.now(),
                'metadata': kwargs
            })
            
            # 调用进入回调
            if new_state in self._on_enter_callbacks:
                try:
                    self._on_enter_callbacks[new_state](old_state, new_state, **kwargs)
                except Exception as e:
                    rospy.logerr(f"Enter callback error for {new_state.name}: {e}")
                    # 回滚状态
                    self.state = old_state
                    raise
            
            rospy.loginfo(f"State transition: {old_state.name} -> {new_state.name}")
            
            return old_state, new_state
    
    def on_enter(self, state: SamplerState, callback: Callable):
        """
        注册状态进入回调
        
        Args:
            state: 状态
            callback: 回调函数 def callback(old_state, new_state, **kwargs)
        """
        self._on_enter_callbacks[state] = callback
    
    def on_exit(self, state: SamplerState, callback: Callable):
        """
        注册状态退出回调
        
        Args:
            state: 状态
            callback: 回调函数 def callback(old_state, new_state, **kwargs)
        """
        self._on_exit_callbacks[state] = callback
    
    def get_metadata(self, key: str, default=None):
        """获取状态元数据"""
        return self._metadata.get(key, default)
    
    def set_metadata(self, key: str, value: Any):
        """设置状态元数据"""
        self._metadata[key] = value
    
    def get_transition_history(self, limit: int = 10):
        """获取最近的状态转换历史"""
        return self._transition_history[-limit:]
    
    def reset(self):
        """重置状态机到IDLE状态（仅在确认安全时使用）"""
        self.state = SamplerState.IDLE
        self._metadata.clear()
        rospy.logwarn("State machine reset to IDLE")

