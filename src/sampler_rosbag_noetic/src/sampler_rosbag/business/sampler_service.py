#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
采集服务模块（ROS1 Noetic版 - 无GMSL）
"""

import threading
from pathlib import Path
from typing import Optional, Dict, Any, List, Set
import shutil
import json
import base64

import rospy
from sensor_msgs.msg import CompressedImage

from ..core import SamplerState, SamplerStateMachine, RosbagRecorder, TopicMonitor
from ..transport import StreamPublisher, StreamConfig
from ..utils.config import SamplerConfig


class SamplerService:
    """
    采集服务（业务逻辑协调器 - ROS1版）
    
    职责:
    - 管理 ROS1 rosbag 录制
    - 管理采集状态
    - 统一预览和进度接口
    """
    
    def __init__(self, config: SamplerConfig):
        """
        初始化采集服务
        
        Args:
            config: 配置对象
        """
        self.config = config
        
        # 状态机
        self.state_machine = SamplerStateMachine()
        
        # 核心组件
        self.recorder: Optional[RosbagRecorder] = None
        self.topic_monitor: Optional[TopicMonitor] = None
        self.stream_publisher = StreamPublisher()
        
        # 存储路径
        self.storage_root: Optional[Path] = None
        self.temp_folder: Optional[Path] = None
        self.storage_start_time = None
        
        # 相机预览订阅
        self.camera_subscriptions: Dict[str, rospy.Subscriber] = {}
        
        # 相机帧缓存
        self._latest_camera_frames: Dict[str, bytes] = {}
        self._frame_lock = threading.Lock()
        
        # 话题到相机的映射表
        self._topic_to_camera = self._build_topic_mapping()
        
        # 注册状态回调
        self._setup_state_callbacks()
        
        rospy.loginfo("SamplerService initialized (ROS1 Noetic)")
    
    def _build_topic_mapping(self) -> Dict[str, str]:
        """构建话题到相机名称的映射表"""
        mapping = {}
        
        if self.config.enable_ros1_cameras:
            for cam in self.config.ros1_cameras:
                if cam.rgb_topic:
                    mapping[cam.rgb_topic] = cam.name
                if cam.depth_topic:
                    mapping[cam.depth_topic] = f"{cam.name}_depth"
        
        rospy.logdebug(f"Built topic mapping: {mapping}")
        return mapping
    
    def _setup_state_callbacks(self):
        """设置状态机回调"""
        self.state_machine.on_enter(
            SamplerState.RECORDING,
            self._on_enter_recording
        )
        self.state_machine.on_exit(
            SamplerState.RECORDING,
            self._on_exit_recording
        )
    
    def _on_enter_recording(self, old_state, new_state, **kwargs):
        """进入录制状态的回调"""
        topics = kwargs.get('topics', [])
        storage_root = kwargs.get('storage_root')
        temp_folder = kwargs.get('temp_folder')
        
        self.storage_root = Path(storage_root)
        self.temp_folder = Path(temp_folder)
        
        # 创建目录
        self.storage_root.mkdir(parents=True, exist_ok=True)
        self.temp_folder.mkdir(parents=True, exist_ok=True)
        
        # 记录开始时间
        self.storage_start_time = rospy.Time.now()
        
        # 准备元信息文件
        self._prepare_meta_info()
        
        # 启动 ROS1 bag 录制器
        self.recorder = RosbagRecorder(self.temp_folder)
        self.recorder.start_recording(topics)
        
        # 启动话题监控器
        self.topic_monitor = TopicMonitor()
        self.topic_monitor.start_monitoring(topics)
        rospy.loginfo(f"Started topic monitoring for {len(topics)} topics")
        
        rospy.loginfo("Recording started")
    
    def _on_exit_recording(self, old_state, new_state, **kwargs):
        """退出录制状态的回调"""
        # 停止 ROS1 bag 录制
        if self.recorder:
            self.recorder.stop_recording()
            self.recorder = None
        
        # 获取统计信息
        if self.topic_monitor:
            counts = self.topic_monitor.get_topic_counts()
            total = sum(counts.values())
            rospy.loginfo(f"Recording stats: {total} messages total")
            self.topic_monitor.cleanup()
            self.topic_monitor = None
        
        # 填充元信息
        if self.storage_root:
            self._fill_meta_info_while_stop()
        
        rospy.loginfo("Recording stopped")
    
    # ========== 公共API ==========
    
    def start_telemetry(
        self, 
        data_folder: str, 
        temp_folder: str,
        topics: Optional[List[str]] = None
    ):
        """
        开始数据采集
        
        Args:
            data_folder: 数据存储目录
            temp_folder: 临时目录
            topics: 要录制的话题列表
        """
        # 幂等性检查
        if self.state_machine.state == SamplerState.RECORDING:
            rospy.logwarn("Already in RECORDING state, ignoring duplicate START_TELEMETRY")
            return
        
        # 使用配置的话题
        if topics is None:
            topics = self.config.get_all_ros1_topics()
        
        # 状态转换
        self.state_machine.transition(
            SamplerState.RECORDING,
            topics=topics,
            storage_root=data_folder,
            temp_folder=temp_folder
        )
    
    def stop_telemetry(self):
        """停止数据采集"""
        current_state = self.state_machine.state
        if current_state == SamplerState.IDLE:
            rospy.logwarn("Already in IDLE state, ignoring STOP_TELEMETRY")
            return
        elif current_state in (SamplerState.STOPPING, SamplerState.POSTPROCESSING):
            rospy.logwarn(f"Already in {current_state.name} state, ignoring STOP_TELEMETRY")
            return
        
        try:
            self.state_machine.transition(SamplerState.STOPPING)
            self.state_machine.transition(SamplerState.IDLE)
        except Exception as e:
            rospy.logerr(f"State transition failed: {e}, forcing reset to IDLE")
            
            # 强制清理资源
            try:
                if self.recorder:
                    self.recorder.stop_recording()
                if self.topic_monitor:
                    self.topic_monitor.cleanup()
                    self.topic_monitor = None
            except Exception as cleanup_error:
                rospy.logerr(f"Error during cleanup: {cleanup_error}")
            
            self.state_machine.reset()
            raise
    
    def data_postprocess(self, data_folder: str, temp_folder: str):
        """
        数据后处理（移动ROS bag文件 + 校验）
        
        Args:
            data_folder: 数据存储目录
            temp_folder: 临时目录
        """
        storage_root = Path(data_folder)
        temp_path = Path(temp_folder)
        
        if not temp_path.exists():
            raise FileNotFoundError(f"Temp folder not found: {temp_path}")
        
        # 查找bag文件
        record_path = temp_path / "record"
        if not record_path.exists():
            raise FileNotFoundError(f"Record folder not found: {record_path}")
        
        # 移动文件
        target_record_dir = storage_root / "record"
        if target_record_dir.exists():
            shutil.rmtree(target_record_dir)
        
        shutil.move(str(record_path), str(target_record_dir))
        
        rospy.loginfo(f"Data postprocessed: {target_record_dir}")
        
        # ===== 校验 bag 文件 =====
        from ..core import validate_and_compare
        
        # 获取实时统计（如果还有）
        realtime_counts = None
        if self.topic_monitor:
            realtime_counts = self.topic_monitor.get_topic_counts()
        
        is_valid, bag_counts, validate_msg = validate_and_compare(
            target_record_dir, 
            realtime_counts
        )
        
        if is_valid:
            rospy.loginfo(f"[Bag Validation] PASSED: {validate_msg}")
        else:
            rospy.logwarn(f"[Bag Validation] FAILED: {validate_msg}")
        
        # 更新 meta_info.json 中的文件大小
        from ..utils import get_dir_kb_size, update_json_inplace
        file_size = get_dir_kb_size(storage_root)
        meta_info_path = storage_root / "meta_info.json"
        if meta_info_path.exists():
            update_json_inplace(meta_info_path, {"file_size": round(file_size, 2)})
            rospy.loginfo(f"Updated file_size: {file_size:.2f} KB")
    
    # ========== 预览相关 ==========
    
    def start_camera_preview(self, cameras: Set[str]):
        """
        启动相机预览
        
        Args:
            cameras: 相机名称集合
        """
        for camera_name in cameras:
            cam_type = self.config.get_camera_type(camera_name)
            if cam_type == "ros1":
                self._subscribe_camera(camera_name)
    
    def stop_camera_preview(self, cameras: Optional[Set[str]] = None):
        """
        停止相机预览
        
        Args:
            cameras: 相机名称集合（如果为None，停止所有）
        """
        cameras_to_stop = cameras or set(self.camera_subscriptions.keys())
        
        for camera_name in cameras_to_stop:
            if camera_name in self.camera_subscriptions:
                self.camera_subscriptions[camera_name].unregister()
                del self.camera_subscriptions[camera_name]
                rospy.loginfo(f"Stopped preview for camera: {camera_name}")
    
    def _subscribe_camera(self, camera_name: str):
        """订阅相机"""
        camera_config = self.config.find_ros1_camera(camera_name)
        if not camera_config:
            rospy.logerr(f"Camera not found: {camera_name}")
            return
        
        def callback(msg: CompressedImage):
            with self._frame_lock:
                self._latest_camera_frames[camera_name] = bytes(msg.data)
        
        sub = rospy.Subscriber(
            camera_config.rgb_topic,
            CompressedImage,
            callback,
            queue_size=1
        )
        
        self.camera_subscriptions[camera_name] = sub
        rospy.loginfo(f"Started preview for camera: {camera_name}")
    
    def get_camera_frame(self, camera_name: str) -> Optional[Dict]:
        """
        获取最新的相机帧
        
        Args:
            camera_name: 相机名称
        
        Returns:
            相机帧数据（base64 编码的 JPEG）
        """
        with self._frame_lock:
            if camera_name not in self._latest_camera_frames:
                return None
            
            data = self._latest_camera_frames[camera_name]
        
        # base64 编码
        base64_data = base64.b64encode(data).decode('utf-8')
        
        return {
            "camera_name": camera_name,
            "image": base64_data,
            "image_type": "BASE64_JPG"
        }
    
    # ========== 进度查询 ==========
    
    def get_progress(self) -> Dict[str, Any]:
        """
        获取采集进度
        
        Returns:
            进度数据
        """
        camera_progress = {}
        joint_progress = {}
        
        # 获取话题统计
        if self.topic_monitor:
            try:
                counts = self.topic_monitor.get_topic_counts()
                
                for topic, count in counts.items():
                    if topic in self._topic_to_camera:
                        camera_progress[self._topic_to_camera[topic]] = count
                    else:
                        # 过滤掉 camera_info 话题
                        if 'camera_info' in topic.lower():
                            continue
                        # 使用完整话题路径作为唯一标识（去掉前导斜杠）
                        # 例如: /astribot_arm_left/joint_space_states -> astribot_arm_left/joint_space_states
                        topic_name = topic.lstrip('/')
                        joint_progress[topic_name] = count
            
            except Exception as e:
                rospy.logwarn(f"Failed to get topic counts: {e}")
        
        # 如果没有数据，返回零计数
        if not camera_progress and not joint_progress:
            all_camera_names = self.config.get_all_camera_names()
            camera_progress = {name: 0 for name in all_camera_names}
        
        # 构建返回数据
        camera_frames = [
            {"name": name, "count": count} 
            for name, count in sorted(camera_progress.items())
        ]
        
        joint_frames = [
            {"name": name, "count": count} 
            for name, count in sorted(joint_progress.items())
        ]
        
        rospy.loginfo(f"Progress: cameras={len(camera_frames)}, joints={len(joint_frames)}")
        
        return {
            "camera_frames": camera_frames,
            "joint_frames": joint_frames
        }
    
    # ========== 其他 ==========
    
    def get_cameras_info(self) -> Dict[str, Any]:
        """获取相机信息（只返回支持预览的相机）"""
        cameras = []
        
        if self.config.enable_ros1_cameras:
            for cam in self.config.ros1_cameras:
                # 只返回启用预览的相机
                if cam.enable_preview:
                    cameras.append({
                        "name": cam.name,
                        "fps": cam.fps,
                        "support_preview": cam.enable_preview,
                        "type": "ros1",
                        "has_depth": cam.has_depth()
                    })
        
        return {
            "openloong_cmd_ver": self.config.openloong_cmd_ver,
            "model": self.config.model,
            "data_format": self.config.data_format,
            "cameras": cameras
        }
    
    def get_state(self) -> SamplerState:
        """获取当前状态"""
        return self.state_machine.state
    
    def _prepare_meta_info(self):
        """准备元信息文件"""
        if not self.storage_root:
            return
        
        try:
            # 尝试从包目录查找
            import rospkg
            rospack = rospkg.RosPack()
            try:
                pkg_path = rospack.get_path('sampler_rosbag')
                config_path = Path(pkg_path) / "config" / "meta_info.json"
            except rospkg.ResourceNotFound:
                config_path = Path(__file__).parent.parent.parent.parent / "config" / "meta_info.json"
            
            target_path = self.storage_root / "meta_info.json"
            
            if config_path.exists():
                shutil.copy(config_path, target_path)
                rospy.loginfo(f"Prepared meta_info.json at {target_path}")
            else:
                # 创建默认模板
                default_meta = {
                    "version": "2.0.0",
                    "create_time": "",
                    "duration": 0,
                    "file_size": 0,
                    "robot_type": "",
                    "camera_list": [],
                    "camera_fps": [],
                    "sensor_type": [],
                    "joint": []
                }
                with open(target_path, 'w', encoding='utf-8') as f:
                    json.dump(default_meta, f, indent=2, ensure_ascii=False)
                rospy.loginfo(f"Created default meta_info.json at {target_path}")
                
        except Exception as e:
            rospy.logerr(f"Failed to prepare meta_info: {e}")
    
    def _fill_meta_info_while_stop(self):
        """停止时填充元信息"""
        if not self.storage_root or not self.storage_start_time:
            return
        
        from ..utils import format_ros_time, get_dir_kb_size, update_json_inplace
        
        try:
            # 计算统计信息
            create_time = format_ros_time(self.storage_start_time)
            duration = (rospy.Time.now() - self.storage_start_time).to_sec()
            file_size = get_dir_kb_size(self.storage_root)
            
            rospy.loginfo(f"Duration: {duration:.2f}s")
            rospy.loginfo(f"File size: {file_size:.2f} KB")
            rospy.loginfo(f"Create time: {create_time}")
            
            # 相机列表
            all_camera_names = self.config.get_all_camera_names()
            
            # 传感器类型
            sensor_type = []
            if self.config.enable_ros1_cameras:
                for cam in self.config.ros1_cameras:
                    if cam.has_depth():
                        sensor_type.append("rgbd")
                    else:
                        sensor_type.append("rgb")
            
            # 相机 FPS
            camera_fps = []
            if self.config.enable_ros1_cameras:
                camera_fps = [cam.fps for cam in self.config.ros1_cameras]
            
            # 构建 joint 列表
            joint_list = [
                {"name": topic.topic_name.split('/')[-1], "fps": topic.fps}
                for topic in self.config.ros1_topics
            ]
            
            # 更新数据
            update_data = {
                "duration": round(duration, 2),
                "file_size": round(file_size, 2),
                "create_time": create_time,
                "robot_type": self.config.model,
                "camera_list": all_camera_names,
                "camera_fps": camera_fps,
                "sensor_type": sensor_type,
                "joint": joint_list
            }
            
            # 更新JSON文件
            meta_info_path = self.storage_root / "meta_info.json"
            if meta_info_path.exists():
                success = update_json_inplace(meta_info_path, update_data)
                if success:
                    rospy.loginfo("Updated meta_info.json successfully")
                else:
                    rospy.logwarn("Failed to update meta_info.json")
            else:
                rospy.logwarn(f"meta_info.json not found at {meta_info_path}")
                
        except Exception as e:
            rospy.logerr(f"Error filling meta_info: {e}")
    
    def cleanup(self):
        """清理资源"""
        # 停止所有流
        self.stream_publisher.stop_all()
        
        # 停止预览
        self.stop_camera_preview()
        
        # 如果正在录制，停止
        if self.state_machine.state == SamplerState.RECORDING:
            self.stop_telemetry()
        
        # 清理话题监控器
        if self.topic_monitor:
            self.topic_monitor.cleanup()
            self.topic_monitor = None
        
        rospy.loginfo("SamplerService cleaned up")

