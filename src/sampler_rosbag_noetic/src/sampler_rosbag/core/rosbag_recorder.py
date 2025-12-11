#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
ROS1 Bag录制器模块

优化点:
- 进程管理
- 优雅的关闭流程（SIGINT -> SIGTERM -> SIGKILL）
- 更好的错误处理
"""

import os
import signal
import subprocess
import time
from pathlib import Path
from typing import List, Optional
import rospy


class RosbagRecorder:
    """ROS1 Bag录制器"""
    
    def __init__(self, storage_root: Path):
        """
        初始化录制器
        
        Args:
            storage_root: 存储根目录
        """
        self.storage_root = Path(storage_root)
        
        # 创建record子目录
        self.record_dir = self.storage_root / "record"
        self.record_dir.mkdir(parents=True, exist_ok=True)
        
        # 进程相关
        self.recording_process: Optional[subprocess.Popen] = None
        self.bag_path: Optional[Path] = None
        
        rospy.loginfo(f"RosbagRecorder initialized at {self.record_dir}")
    
    def start_recording(
        self, 
        topics: List[str], 
        all_topics: bool = False,
        exclude_topics: Optional[List[str]] = None
    ):
        """
        开始录制
        
        Args:
            topics: 要录制的话题列表
            all_topics: 是否录制所有话题
            exclude_topics: 排除的话题列表
        """
        if self.recording_process:
            rospy.logwarn("Recording already in progress")
            return
        
        # 构建录制命令
        bag_name = "raw_data"
        self.bag_path = self.record_dir / f"{bag_name}.bag"
        
        cmd = ["rosbag", "record", "-O", str(self.record_dir / bag_name)]
        
        if all_topics:
            cmd.append("-a")
            if exclude_topics:
                for topic in exclude_topics:
                    cmd.extend(["-x", topic])
        else:
            cmd.extend(topics)
        
        # 启动录制进程
        rospy.loginfo(f"Launching rosbag command: {' '.join(cmd)}")
        
        try:
            self.recording_process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                preexec_fn=os.setsid  # 新进程组
            )
            
            # 等待一小段时间确保进程真正启动
            time.sleep(0.5)
            
            # 检查进程是否立即崩溃
            if self.recording_process.poll() is not None:
                _, stderr = self.recording_process.communicate()
                self.recording_process = None
                error_msg = f"Rosbag process failed to start: {stderr.decode()}"
                rospy.logerr(error_msg)
                raise RuntimeError(error_msg)
            
            rospy.loginfo(f"Rosbag process started successfully (PID: {self.recording_process.pid})")
            rospy.loginfo(f"Recording topics: {topics if not all_topics else 'ALL'}")
            
        except Exception as e:
            rospy.logerr(f"Failed to start rosbag: {e}")
            raise
    
    def stop_recording(self):
        """
        停止录制（优雅关闭）
        
        关闭流程: SIGINT -> SIGTERM -> SIGKILL
        """
        if not self.recording_process:
            rospy.logwarn("No recording in progress")
            return
        
        try:
            pgid = os.getpgid(self.recording_process.pid)
            
            # Step 1: SIGINT (Ctrl+C)
            rospy.loginfo("Sending SIGINT to recording process...")
            os.killpg(pgid, signal.SIGINT)
            
            if self._wait_process(timeout=10):
                rospy.loginfo("Recording stopped gracefully (SIGINT)")
                return
            
            # Step 2: SIGTERM
            rospy.logwarn("Sending SIGTERM to recording process...")
            os.killpg(pgid, signal.SIGTERM)
            
            if self._wait_process(timeout=5):
                rospy.loginfo("Recording stopped (SIGTERM)")
                return
            
            # Step 3: SIGKILL (last resort)
            rospy.logerr("Force killing recording process")
            os.killpg(pgid, signal.SIGKILL)
            self._wait_process(timeout=2)
            
        except Exception as e:
            rospy.logerr(f"Error stopping recording: {e}")
        finally:
            self.recording_process = None
    
    def _wait_process(self, timeout: float) -> bool:
        """
        等待进程结束
        
        Args:
            timeout: 超时时间（秒）
        
        Returns:
            进程是否在超时内结束
        """
        try:
            self.recording_process.wait(timeout=timeout)
            return True
        except subprocess.TimeoutExpired:
            return False
    
    def get_bag_path(self) -> Optional[Path]:
        """
        获取bag文件路径
        
        Returns:
            bag文件路径
        """
        # 查找生成的bag文件
        bag_files = list(self.record_dir.glob("*.bag"))
        if bag_files:
            # 返回最新的bag文件
            return max(bag_files, key=lambda p: p.stat().st_mtime)
        return self.bag_path
    
    def is_recording(self) -> bool:
        """检查是否正在录制"""
        return self.recording_process is not None and self.recording_process.poll() is None
    
    def close(self):
        """关闭录制器"""
        if self.is_recording():
            self.stop_recording()
        rospy.loginfo("RosbagRecorder closed")

