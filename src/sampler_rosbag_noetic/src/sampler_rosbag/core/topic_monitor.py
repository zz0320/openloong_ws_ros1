#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
话题监控模块（ROS1版）

设计理念:
- 通过订阅 ROS1 话题来实时统计消息数量
- 极致轻量：回调只做计数，不处理消息内容
"""

import threading
from typing import Dict, List
import time
import rospy
from rospy import AnyMsg


class TopicMonitor:
    """
    话题监控器（ROS1版）
    
    性能优化:
    - AnyMsg 订阅，跳过消息反序列化
    - 列表索引计数
    - 线程安全计数
    """
    
    def __init__(self):
        self._topics: List[str] = []
        self._counts: List[int] = []
        self._topic_idx: Dict[str, int] = {}
        self._subs: Dict[str, rospy.Subscriber] = {}
        
        self._running = False
        self._start_time = 0.0
        self._lock = threading.Lock()
    
    def start_monitoring(self, topics: List[str]):
        """开始监控"""
        if self._running:
            return
        
        self._running = True
        self._start_time = time.time()
        
        # 构建索引映射
        for i, topic in enumerate(topics):
            self._topics.append(topic)
            self._counts.append(0)
            self._topic_idx[topic] = i
        
        # 订阅话题
        for topic in topics:
            self._subscribe(topic)
        
        rospy.loginfo(f"Started monitoring {len(topics)} topics")
    
    def _subscribe(self, topic: str):
        """订阅单个话题"""
        if topic in self._subs:
            return
        
        try:
            idx = self._topic_idx[topic]
            
            # 使用 AnyMsg 跳过消息反序列化
            sub = rospy.Subscriber(
                topic,
                AnyMsg,
                callback=lambda msg, i=idx: self._count(i),
                queue_size=1
            )
            
            self._subs[topic] = sub
            rospy.loginfo(f"Subscribed to {topic} [AnyMsg mode]")
            
        except Exception as e:
            rospy.logerr(f"Subscribe failed for {topic}: {e}")
    
    def _count(self, idx: int):
        """计数（线程安全）"""
        with self._lock:
            self._counts[idx] += 1
    
    def get_topic_counts(self) -> Dict[str, int]:
        """获取计数"""
        with self._lock:
            return {self._topics[i]: self._counts[i] for i in range(len(self._topics))}
    
    def cleanup(self):
        """清理"""
        self._running = False
        
        # 打印统计
        elapsed = time.time() - self._start_time
        total = sum(self._counts)
        rospy.loginfo(
            f"Topic Monitor Stats - Elapsed: {elapsed:.1f}s, "
            f"Total: {total}, Topics: {len(self._topics)}, "
            f"Subscribed: {len(self._subs)}"
        )
        
        # 取消订阅
        for topic, sub in self._subs.items():
            try:
                sub.unregister()
            except Exception:
                pass
        
        self._subs.clear()
        rospy.loginfo("Topic monitor cleaned up")

