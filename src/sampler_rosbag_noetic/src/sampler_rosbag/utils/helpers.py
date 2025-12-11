#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""辅助函数模块"""

import os
import json
from pathlib import Path
from typing import Union, Dict, Any
import datetime
import rospy


def format_ros_time(timestamp) -> str:
    """
    将ROS时间戳转换为格式化字符串
    
    Args:
        timestamp: ROS时间戳 (rospy.Time)
    
    Returns:
        格式化的时间字符串
    """
    try:
        seconds = timestamp.to_sec()
        dt = datetime.datetime.fromtimestamp(seconds)
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except Exception as e:
        rospy.logwarn(f"Failed to format ROS time: {e}")
        return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_dir_size_mb(path: Union[str, Path]) -> float:
    """
    获取目录大小（MB）
    
    Args:
        path: 目录路径
    
    Returns:
        大小（MB）
    """
    total_size = 0
    path = Path(path)
    
    if path.is_file():
        try:
            return path.stat().st_size / (1024 * 1024)
        except (FileNotFoundError, OSError):
            return 0.0
    
    for dirpath, dirnames, filenames in os.walk(path):
        for filename in filenames:
            filepath = Path(dirpath) / filename
            try:
                if filepath.exists():
                    total_size += filepath.stat().st_size
            except (FileNotFoundError, OSError, PermissionError):
                continue
    
    return total_size / (1024 * 1024)


def get_dir_kb_size(path: Union[str, Path]) -> float:
    """
    获取目录大小（KB）
    
    Args:
        path: 目录路径
    
    Returns:
        大小（KB）
    """
    total_size = 0
    path = Path(path)
    
    if path.is_file():
        try:
            return path.stat().st_size / 1024
        except (FileNotFoundError, OSError):
            return 0.0
    
    for dirpath, dirnames, filenames in os.walk(path):
        for filename in filenames:
            filepath = Path(dirpath) / filename
            try:
                if filepath.exists():
                    total_size += filepath.stat().st_size
            except (FileNotFoundError, OSError, PermissionError):
                continue
    
    return total_size / 1024


def update_json_inplace(json_file: Union[str, Path], update_data: Dict[str, Any]) -> bool:
    """
    更新JSON文件内容（原地更新）
    
    Args:
        json_file: JSON文件路径
        update_data: 要更新的数据
    
    Returns:
        是否更新成功
    """
    json_file = Path(json_file)
    if not json_file.exists():
        return False
    
    try:
        with open(json_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        # 递归更新
        def update_dict(target, source):
            for key, value in source.items():
                if key in target and isinstance(target[key], dict) and isinstance(value, dict):
                    update_dict(target[key], value)
                else:
                    target[key] = value
        
        update_dict(data, update_data)
        
        with open(json_file, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        
        return True
    except Exception as e:
        rospy.logerr(f"更新JSON文件失败: {e}")
        return False

