#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
流发布器模块（ROS1版）

设计理念:
- 统一的流式数据推送（相机预览、进度更新等）
- 使用线程定时器实现
"""

import threading
from dataclasses import dataclass
from typing import Callable, Dict, Any, Optional
import time
import rospy


@dataclass
class StreamConfig:
    """流配置"""
    name: str                           # 流名称
    interval: float                     # 推送间隔（秒）
    data_source: Callable[[], Any]      # 数据源函数
    message_type: str = "StreamData"    # 消息类型
    cmd_override: Optional[str] = None  # 自定义命令名


class StreamPublisher:
    """
    通用流发布器
    
    功能:
    - 管理多个流的并发推送
    - 自动错误恢复
    - 性能监控
    """
    
    def __init__(self):
        """初始化流发布器"""
        self._streams: Dict[str, threading.Thread] = {}
        self._stop_events: Dict[str, threading.Event] = {}
        self._stats: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()
    
    def _publish_stream(
        self, 
        config: StreamConfig, 
        send_callback: Callable[[str, str, Dict], None],
        stop_event: threading.Event
    ):
        """
        发布单个流（内部方法）
        
        Args:
            config: 流配置
            send_callback: 发送回调函数
            stop_event: 停止事件
        """
        stream_name = config.name
        
        # 初始化统计
        with self._lock:
            self._stats[stream_name] = {
                'sent': 0,
                'errors': 0,
                'start_time': time.time()
            }
        
        rospy.loginfo(f"Stream '{stream_name}' started (interval={config.interval}s)")
        
        while not stop_event.is_set():
            try:
                # 获取数据
                try:
                    data = config.data_source()
                except Exception as e:
                    with self._lock:
                        if stream_name in self._stats:
                            self._stats[stream_name]['errors'] += 1
                    rospy.logwarn(f"Stream '{stream_name}' data_source error: {e}")
                    stop_event.wait(config.interval)
                    continue
                
                if data is not None:
                    # 发送数据
                    cmd = config.cmd_override if config.cmd_override else f"SEND_{stream_name.upper()}"
                    
                    try:
                        send_callback(cmd, config.message_type, data)
                        with self._lock:
                            if stream_name in self._stats:
                                self._stats[stream_name]['sent'] += 1
                    except Exception as e:
                        with self._lock:
                            if stream_name in self._stats:
                                self._stats[stream_name]['errors'] += 1
                        rospy.logwarn(f"Stream '{stream_name}' send error: {e}")
                
                # 等待下次推送
                stop_event.wait(config.interval)
                
            except Exception as e:
                with self._lock:
                    if stream_name in self._stats:
                        self._stats[stream_name]['errors'] += 1
                rospy.logerr(f"Stream '{stream_name}' unexpected error: {e}")
                stop_event.wait(config.interval)
        
        rospy.loginfo(f"Stream '{stream_name}' stopped")
    
    def start(
        self, 
        config: StreamConfig, 
        send_callback: Callable[[str, str, Dict], None]
    ):
        """
        启动流
        
        Args:
            config: 流配置
            send_callback: 发送回调函数
        """
        stream_name = config.name
        
        # 如果已存在，先停止
        if stream_name in self._streams:
            self.stop(stream_name)
        
        # 创建停止事件
        stop_event = threading.Event()
        self._stop_events[stream_name] = stop_event
        
        # 创建线程
        thread = threading.Thread(
            target=self._publish_stream,
            args=(config, send_callback, stop_event),
            daemon=True,
            name=f"Stream-{stream_name}"
        )
        
        self._streams[stream_name] = thread
        thread.start()
        
        rospy.loginfo(f"Stream '{stream_name}' registered")
    
    def stop(self, stream_name: str):
        """
        停止流
        
        Args:
            stream_name: 流名称
        """
        if stream_name in self._stop_events:
            self._stop_events[stream_name].set()
            del self._stop_events[stream_name]
        
        if stream_name in self._streams:
            thread = self._streams[stream_name]
            thread.join(timeout=2.0)
            del self._streams[stream_name]
            
            # 输出统计
            with self._lock:
                if stream_name in self._stats:
                    stats = self._stats[stream_name]
                    duration = time.time() - stats['start_time']
                    rospy.loginfo(
                        f"Stream '{stream_name}' stats: "
                        f"Sent={stats['sent']}, "
                        f"Errors={stats['errors']}, "
                        f"Duration={duration:.1f}s"
                    )
                    del self._stats[stream_name]
    
    def stop_all(self):
        """停止所有流"""
        stream_names = list(self._streams.keys())
        for name in stream_names:
            self.stop(name)
    
    def is_running(self, stream_name: str) -> bool:
        """检查流是否在运行"""
        return stream_name in self._streams and self._streams[stream_name].is_alive()
    
    def get_active_streams(self):
        """获取活跃的流列表"""
        return [name for name, thread in self._streams.items() if thread.is_alive()]
    
    def get_stats(self, stream_name: Optional[str] = None):
        """获取统计信息"""
        with self._lock:
            if stream_name:
                return self._stats.get(stream_name, {})
            return self._stats.copy()

