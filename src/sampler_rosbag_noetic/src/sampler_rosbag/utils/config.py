#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
配置管理模块（ROS1 Noetic版 - 无GMSL）

配置分为两大模块：
1. ROS1 非图像话题 - 关节数据等
2. ROS1 图像话题 - RGB + 深度
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Dict, Optional
import rospy


# ============================================================
# 1. ROS1 非图像话题配置
# ============================================================

@dataclass
class ROS1TopicConfig:
    """ROS1 非图像话题配置（关节数据等）"""
    topic_name: str                 # 话题名称
    fps: int = 200                  # 预期频率（用于监控）
    
    def __repr__(self):
        return f"ROS1Topic({self.topic_name}, {self.fps}Hz)"


# ============================================================
# 2. ROS1 图像话题配置
# ============================================================

@dataclass
class ROS1CameraConfig:
    """ROS1 相机配置（RGB + 可选深度）"""
    name: str                       # 相机名称（如 "head"）
    rgb_topic: str                  # RGB 图像话题（CompressedImage）
    depth_topic: str = ""           # 深度话题（可选，Image格式）
    fps: int = 30                   # 预期帧率
    enable_preview: bool = True     # 是否启用预览（仅 RGB）
    
    def has_depth(self) -> bool:
        """是否配置了深度话题"""
        return bool(self.depth_topic)
    
    def __repr__(self):
        depth_info = f", depth={self.depth_topic}" if self.has_depth() else ""
        return f"ROS1Camera({self.name}, {self.rgb_topic}{depth_info})"


# ============================================================
# 主配置类
# ============================================================

@dataclass
class SamplerConfig:
    """
    采集器总配置（ROS1版 - 无GMSL）
    
    模块1: ROS1 非图像话题（关节数据等）
    模块2: ROS1 图像话题（RGB + 深度）
    """
    
    # ===== 存储配置 =====
    data_storage_root: str = "/tmp/data_storage"
    temp_folder: str = "/tmp/ros_bags"
    camera_save_root: str = "camera"
    depth_output_dir: str = "depth"
    
    # ===== 模块1: ROS1 非图像话题 =====
    ros1_topics: List[ROS1TopicConfig] = field(default_factory=list)
    
    # ===== 模块2: ROS1 图像话题 =====
    enable_ros1_cameras: bool = True
    ros1_cameras: List[ROS1CameraConfig] = field(default_factory=list)
    
    # ===== WebSocket 配置 =====
    websocket_port: int = 18780
    
    # ===== 协议配置 =====
    openloong_cmd_ver: str = "2.0.0"
    data_format: str = "COMMON_V2"
    model: str = "QINGLONG_HAND"
    
    def __post_init__(self):
        """初始化后处理"""
        if self.enable_ros1_cameras and not self.ros1_cameras:
            rospy.logwarn("enable_ros1_cameras=True but no cameras configured")
    
    # ===== 便捷查询方法 =====
    
    def get_all_ros1_topics(self) -> List[str]:
        """获取所有需要录制的 ROS1 话题（非图像 + 图像）"""
        topics = []
        
        # 添加非图像话题
        for topic_cfg in self.ros1_topics:
            topics.append(topic_cfg.topic_name)
        
        # 添加 ROS1 相机话题（如果启用）
        if self.enable_ros1_cameras:
            for cam in self.ros1_cameras:
                topics.append(cam.rgb_topic)
                if cam.has_depth():
                    topics.append(cam.depth_topic)
        
        return topics
    
    def get_all_camera_names(self) -> List[str]:
        """获取所有相机名称"""
        names = []
        if self.enable_ros1_cameras:
            names.extend([cam.name for cam in self.ros1_cameras])
        return names
    
    def get_cameras_with_preview(self) -> List[str]:
        """获取支持预览的相机名称"""
        names = []
        if self.enable_ros1_cameras:
            for cam in self.ros1_cameras:
                rospy.loginfo(f"Camera '{cam.name}' enable_preview={cam.enable_preview}")
            names.extend([cam.name for cam in self.ros1_cameras if cam.enable_preview])
        rospy.loginfo(f"Cameras with preview enabled: {names}")
        return names
    
    def get_cameras_with_depth(self) -> Dict[str, str]:
        """获取配置了深度的相机及其类型"""
        result = {}
        if self.enable_ros1_cameras:
            for cam in self.ros1_cameras:
                if cam.has_depth():
                    result[cam.name] = "ros1"
        return result
    
    def find_ros1_camera(self, name: str) -> Optional[ROS1CameraConfig]:
        """根据名称查找 ROS1 相机配置"""
        if not self.enable_ros1_cameras:
            return None
        for cam in self.ros1_cameras:
            if cam.name == name:
                return cam
        return None
    
    def get_camera_type(self, name: str) -> Optional[str]:
        """获取相机类型"""
        if self.find_ros1_camera(name):
            return "ros1"
        return None
    
    # ===== 从 ROS 参数服务器加载 =====
    
    @classmethod
    def from_ros_params(cls, namespace: str = "~") -> 'SamplerConfig':
        """
        从 ROS 参数服务器创建配置
        
        Args:
            namespace: 参数命名空间（默认私有命名空间）
        
        Returns:
            配置对象
        """
        # 1. 基本参数
        data_storage_root = rospy.get_param(f"{namespace}data_storage_root", "/tmp/data_storage")
        temp_folder = rospy.get_param(f"{namespace}temp_folder", "/tmp/ros_bags")
        camera_save_root = rospy.get_param(f"{namespace}camera_save_root", "camera")
        depth_output_dir = rospy.get_param(f"{namespace}depth_output_dir", "depth")
        
        websocket_port = rospy.get_param(f"{namespace}websocket_port", 18780)
        openloong_cmd_ver = rospy.get_param(f"{namespace}openloong_cmd_ver", "2.0.0")
        data_format = rospy.get_param(f"{namespace}data_format", "COMMON_V2")
        model = rospy.get_param(f"{namespace}model", "QINGLONG_HAND")
        
        # 2. 模块1: ROS1 非图像话题
        topic_names = rospy.get_param(f"{namespace}ros1_topics/names", [])
        topic_fpses = rospy.get_param(f"{namespace}ros1_topics/fpses", [200])
        
        # 过滤空字符串
        topic_names = [n for n in topic_names if n]
        
        ros1_topics = []
        for i, name in enumerate(topic_names):
            fps = topic_fpses[i] if i < len(topic_fpses) else 200
            ros1_topics.append(ROS1TopicConfig(topic_name=name, fps=fps))
        
        # 3. 模块2: ROS1 图像话题
        enable_ros1_cameras = rospy.get_param(f"{namespace}enable_ros1_cameras", True)
        ros1_cam_names = rospy.get_param(f"{namespace}ros1_cameras/names", [])
        ros1_rgb_topics = rospy.get_param(f"{namespace}ros1_cameras/rgb_topics", [])
        ros1_depth_topics = rospy.get_param(f"{namespace}ros1_cameras/depth_topics", [])
        ros1_fpses = rospy.get_param(f"{namespace}ros1_cameras/fpses", [30])
        ros1_previews = rospy.get_param(f"{namespace}ros1_cameras/enable_previews", [True])
        
        # 过滤空字符串
        ros1_cam_names = [n for n in ros1_cam_names if n]
        
        ros1_cameras = []
        for i, name in enumerate(ros1_cam_names):
            rgb_topic = ros1_rgb_topics[i] if i < len(ros1_rgb_topics) else ""
            depth_topic = ros1_depth_topics[i] if i < len(ros1_depth_topics) else ""
            fps = ros1_fpses[i] if i < len(ros1_fpses) else 30
            preview = ros1_previews[i] if i < len(ros1_previews) else True
            
            ros1_cameras.append(ROS1CameraConfig(
                name=name,
                rgb_topic=rgb_topic,
                depth_topic=depth_topic,
                fps=fps,
                enable_preview=preview
            ))
        
        # 4. 创建配置对象
        config = cls(
            data_storage_root=data_storage_root,
            temp_folder=temp_folder,
            camera_save_root=camera_save_root,
            depth_output_dir=depth_output_dir,
            
            ros1_topics=ros1_topics,
            
            enable_ros1_cameras=enable_ros1_cameras,
            ros1_cameras=ros1_cameras,
            
            websocket_port=websocket_port,
            openloong_cmd_ver=openloong_cmd_ver,
            data_format=data_format,
            model=model
        )
        
        return config
    
    def print_summary(self):
        """打印配置摘要（用于调试）"""
        print("\n" + "="*60)
        print("  Sampler Configuration Summary (ROS1 Noetic)")
        print("="*60)
        
        print(f"\n[Storage]")
        print(f"  Data Root: {self.data_storage_root}")
        print(f"  Temp Folder: {self.temp_folder}")
        
        print(f"\n[Module 1: ROS1 Topics] ({len(self.ros1_topics)} topics)")
        for topic in self.ros1_topics:
            print(f"  - {topic}")
        
        print(f"\n[Module 2: ROS1 Cameras] (enabled={self.enable_ros1_cameras}, {len(self.ros1_cameras)} cameras)")
        for cam in self.ros1_cameras:
            preview_status = "✓" if cam.enable_preview else "✗"
            print(f"  - {cam.name}: preview={preview_status}, rgb={cam.rgb_topic}")
        
        print(f"\n[Depth Summary]")
        depth_cams = self.get_cameras_with_depth()
        if depth_cams:
            for name, cam_type in depth_cams.items():
                print(f"  - {name} ({cam_type})")
        else:
            print(f"  No depth cameras configured")
        
        print("="*60 + "\n")

