#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
ROS1 Bag 文件校验模块

功能:
- 使用 rosbag info 验证 bag 文件完整性
- 获取话题消息数量统计
- 与实时监控数据对比
"""

import subprocess
import re
from pathlib import Path
from typing import Dict, Optional, Tuple
import rospy


class BagValidator:
    """ROS1 Bag 文件校验器"""
    
    def __init__(self, logger=None):
        self.logger = logger
    
    def _log_info(self, msg: str):
        if self.logger:
            self.logger.info(msg)
        else:
            rospy.loginfo(msg)
    
    def _log_warn(self, msg: str):
        if self.logger:
            self.logger.warning(msg)
        else:
            rospy.logwarn(msg)
    
    def _log_error(self, msg: str):
        if self.logger:
            self.logger.error(msg)
        else:
            rospy.logerr(msg)
    
    def validate_bag(self, bag_path: Path) -> Tuple[bool, Dict[str, int], str]:
        """
        校验 bag 文件
        
        Args:
            bag_path: bag 文件路径
        
        Returns:
            (is_valid, topic_counts, message)
            - is_valid: 是否有效
            - topic_counts: 话题消息数量 {topic_name: count}
            - message: 校验结果消息
        """
        if not bag_path.exists():
            return False, {}, f"Bag file not found: {bag_path}"
        
        # 检查文件大小
        file_size = bag_path.stat().st_size
        if file_size == 0:
            return False, {}, f"Bag file is empty: {bag_path}"
        
        try:
            # 使用 rosbag info 获取信息
            result = subprocess.run(
                ["rosbag", "info", "--yaml", str(bag_path)],
                capture_output=True,
                text=True,
                timeout=30
            )
            
            if result.returncode != 0:
                return False, {}, f"rosbag info failed: {result.stderr}"
            
            # 解析输出
            topic_counts = self._parse_rosbag_info(result.stdout)
            
            if not topic_counts:
                return False, {}, "No topics found in bag file"
            
            total_messages = sum(topic_counts.values())
            
            msg = (
                f"Bag validation passed: {len(topic_counts)} topics, "
                f"{total_messages} messages, {file_size / 1024 / 1024:.2f} MB"
            )
            
            return True, topic_counts, msg
            
        except subprocess.TimeoutExpired:
            return False, {}, "rosbag info timeout (bag may be corrupted)"
        except Exception as e:
            return False, {}, f"Validation error: {e}"
    
    def _parse_rosbag_info(self, yaml_output: str) -> Dict[str, int]:
        """
        解析 rosbag info --yaml 输出
        
        Args:
            yaml_output: rosbag info 的 YAML 输出
        
        Returns:
            话题消息数量字典
        """
        topic_counts = {}
        
        # 解析 topics 部分
        # 格式类似:
        # topics:
        #   - topic: /some/topic
        #     type: sensor_msgs/Image
        #     messages: 1234
        
        in_topics = False
        current_topic = None
        
        for line in yaml_output.split('\n'):
            line = line.strip()
            
            if line == 'topics:':
                in_topics = True
                continue
            
            if in_topics:
                if line.startswith('- topic:'):
                    current_topic = line.split(':', 1)[1].strip()
                elif line.startswith('messages:') and current_topic:
                    try:
                        count = int(line.split(':', 1)[1].strip())
                        topic_counts[current_topic] = count
                    except ValueError:
                        pass
                    current_topic = None
        
        return topic_counts
    
    def compare_counts(
        self, 
        realtime_counts: Dict[str, int], 
        bag_counts: Dict[str, int]
    ) -> Tuple[bool, str]:
        """
        对比实时统计和 bag 统计
        
        Args:
            realtime_counts: 实时监控统计
            bag_counts: bag 文件统计
        
        Returns:
            (is_match, message)
        """
        rt_total = sum(realtime_counts.values())
        bag_total = sum(bag_counts.values())
        
        diff = bag_total - rt_total
        diff_percent = abs(diff) / max(rt_total, 1) * 100
        
        # 允许 5% 的误差（因为停止时可能有少量消息丢失）
        is_match = diff_percent < 5
        
        msg = (
            f"Count comparison: realtime={rt_total}, bag={bag_total}, "
            f"diff={diff:+d} ({diff_percent:.1f}%)"
        )
        
        if is_match:
            self._log_info(f"[OK] {msg}")
        else:
            self._log_warn(f"[MISMATCH] {msg}")
        
        return is_match, msg
    
    def find_bag_file(self, record_dir: Path) -> Optional[Path]:
        """
        在目录中查找 bag 文件
        
        Args:
            record_dir: record 目录
        
        Returns:
            bag 文件路径（如果找到）
        """
        bag_files = list(record_dir.glob("*.bag"))
        
        if not bag_files:
            return None
        
        # 返回最新的 bag 文件
        return max(bag_files, key=lambda p: p.stat().st_mtime)


def validate_and_compare(
    record_dir: Path,
    realtime_counts: Optional[Dict[str, int]] = None
) -> Tuple[bool, Dict[str, int], str]:
    """
    便捷函数：校验 bag 文件并与实时统计对比
    
    Args:
        record_dir: record 目录
        realtime_counts: 实时监控统计（可选）
    
    Returns:
        (is_valid, bag_counts, message)
    """
    validator = BagValidator()
    
    # 查找 bag 文件
    bag_path = validator.find_bag_file(record_dir)
    if not bag_path:
        return False, {}, f"No bag file found in {record_dir}"
    
    rospy.loginfo(f"Validating bag file: {bag_path}")
    
    # 校验 bag 文件
    is_valid, bag_counts, msg = validator.validate_bag(bag_path)
    
    if not is_valid:
        rospy.logerr(f"Bag validation failed: {msg}")
        return False, {}, msg
    
    rospy.loginfo(msg)
    
    # 如果提供了实时统计，进行对比
    if realtime_counts:
        is_match, compare_msg = validator.compare_counts(realtime_counts, bag_counts)
        msg = f"{msg}; {compare_msg}"
    
    return is_valid, bag_counts, msg


