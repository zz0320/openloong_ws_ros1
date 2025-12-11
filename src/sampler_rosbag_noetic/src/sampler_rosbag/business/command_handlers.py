#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
命令处理器模块（ROS1版）

使用装饰器模式注册所有WebSocket命令处理器
"""

import time
import threading
from typing import Dict, Any
import rospy

from ..transport import route_handler, ResponseBuilder
from ..transport import StreamConfig


@route_handler("GET_INFO")
def handle_get_info(data: Dict[str, Any], ctx: Dict[str, Any]):
    """获取系统信息"""
    service = ctx['service']
    info = service.get_cameras_info()
    return ResponseBuilder.success(data=info)


@route_handler("GET_CAMERA_INFO")
def handle_get_camera_info(data: Dict[str, Any], ctx: Dict[str, Any]):
    """获取相机信息（与GET_INFO相同）"""
    return handle_get_info(data, ctx)


@route_handler("START_TELEMETRY")
def handle_start_telemetry(data: Dict[str, Any], ctx: Dict[str, Any]):
    """开始数据采集"""
    service = ctx['service']
    stream_publisher = ctx['stream_publisher']
    websocket = ctx['websocket']
    
    data_folder = data.get('data_folder', service.config.data_storage_root)
    temp_folder = data.get('temp_folder', service.config.temp_folder)
    
    try:
        # 确保预览正在运行（仅启用预览的相机）
        preview_cameras = set(service.config.get_cameras_with_preview())
        active_camera_streams = {
            name.replace("camera_", "") 
            for name in stream_publisher.get_active_streams() 
            if name.startswith("camera_")
        }
        
        # 如果没有相机预览流在运行，启动支持预览的相机
        if not active_camera_streams:
            service.start_camera_preview(preview_cameras)
            
            # 为每个相机创建预览流
            ws_server = ctx['ws_server']
            mid_ref = ctx['mid']
            
            for camera_name in preview_cameras:
                stream_config = StreamConfig(
                    name=f"camera_{camera_name}",
                    interval=0.033,  # 30fps
                    data_source=lambda name=camera_name: service.get_camera_frame(name),
                    message_type="CameraFramePayload",
                    cmd_override="SEND_CAMERA_FRAME"
                )
                
                stream_publisher.start(
                    stream_config,
                    lambda cmd, type, data, ws=websocket, server=ws_server, m=mid_ref: 
                        server.send(ws, cmd, type, m, data)
                )
        
        # 开始采集
        service.start_telemetry(data_folder, temp_folder)
        
        # 延迟启动进度流
        def delayed_start_progress():
            time.sleep(0.5)
            
            from ..core import SamplerState
            if service.get_state() != SamplerState.RECORDING:
                rospy.logwarn("Recording stopped before progress stream could start")
                return
            
            rospy.loginfo("Starting progress stream")
            
            progress_config = StreamConfig(
                name="sampler_process",
                interval=0.2,  # 5fps
                data_source=service.get_progress,
                message_type="SamplerProgressPayload",
                cmd_override="SEND_SAMPLER_PROCESS"
            )
            
            ws_server = ctx['ws_server']
            mid_ref = ctx['mid']
            
            stream_publisher.start(
                progress_config,
                lambda cmd, type, data, ws=websocket, server=ws_server, m=mid_ref: 
                    server.send(ws, cmd, type, m, data)
            )
        
        # 在独立线程中启动
        threading.Thread(target=delayed_start_progress, daemon=True).start()
        
        return ResponseBuilder.success(message="Telemetry started")
        
    except Exception as e:
        return ResponseBuilder.from_exception(e)


@route_handler("STOP_TELEMETRY")
def handle_stop_telemetry(data: Dict[str, Any], ctx: Dict[str, Any]):
    """停止数据采集"""
    service = ctx['service']
    stream_publisher = ctx['stream_publisher']
    
    try:
        # 先停止进度流
        stream_publisher.stop("sampler_process")
        
        # 等待流完全停止
        time.sleep(0.5)
        
        # 停止采集
        service.stop_telemetry()
        
        return ResponseBuilder.success(message="Telemetry stopped")
        
    except Exception as e:
        return ResponseBuilder.from_exception(e)


@route_handler("START_PREVIEW")
def handle_start_preview(data: Dict[str, Any], ctx: Dict[str, Any]):
    """开始相机预览"""
    service = ctx['service']
    stream_publisher = ctx['stream_publisher']
    websocket = ctx['websocket']
    
    camera_names = data.get('camera_names', [])
    
    if not camera_names:
        # 默认只启动支持预览的相机
        camera_names = service.config.get_cameras_with_preview()
    else:
        # 过滤掉不支持预览的相机
        preview_cameras = set(service.config.get_cameras_with_preview())
        camera_names = [name for name in camera_names if name in preview_cameras]
    
    try:
        # 启动相机订阅
        service.start_camera_preview(set(camera_names))
        
        # 为每个相机创建流
        ws_server = ctx['ws_server']
        mid_ref = ctx['mid']
        
        for camera_name in camera_names:
            stream_config = StreamConfig(
                name=f"camera_{camera_name}",
                interval=0.033,  # 30fps
                data_source=lambda name=camera_name: service.get_camera_frame(name),
                message_type="CameraFramePayload",
                cmd_override="SEND_CAMERA_FRAME"
            )
            
            stream_publisher.start(
                stream_config,
                lambda cmd, type, data, ws=websocket, server=ws_server, m=mid_ref: 
                    server.send(ws, cmd, type, m, data)
            )
        
        return ResponseBuilder.success(message="Preview started")
        
    except Exception as e:
        return ResponseBuilder.from_exception(e)


@route_handler("STOP_PREVIEW")
def handle_stop_preview(data: Dict[str, Any], ctx: Dict[str, Any]):
    """停止相机预览"""
    service = ctx['service']
    stream_publisher = ctx['stream_publisher']
    
    camera_names = data.get('camera_names', [])
    
    if not camera_names:
        camera_names = list(service.camera_subscriptions.keys())
    
    try:
        # 停止相机订阅
        service.stop_camera_preview(set(camera_names))
        
        # 停止流
        for camera_name in camera_names:
            stream_publisher.stop(f"camera_{camera_name}")
        
        return ResponseBuilder.success(message="Preview stopped")
        
    except Exception as e:
        return ResponseBuilder.from_exception(e)


@route_handler("DATA_POSTPROCESS")
def handle_data_postprocess(data: Dict[str, Any], ctx: Dict[str, Any]):
    """数据后处理"""
    service = ctx['service']
    
    data_folder = data.get('data_folder', '')
    temp_folder = data.get('temp_folder', '')
    
    try:
        service.data_postprocess(data_folder, temp_folder)
        
        return ResponseBuilder.success(
            data={"progress": 1.0},
            message="Postprocessing completed"
        )
        
    except Exception as e:
        return ResponseBuilder.from_exception(e)


@route_handler("RECOVER")
def handle_recover(data: Dict[str, Any], ctx: Dict[str, Any]):
    """恢复到初始状态"""
    service = ctx['service']
    stream_publisher = ctx['stream_publisher']
    
    try:
        # 停止所有流
        stream_publisher.stop_all()
        
        # 停止预览
        service.stop_camera_preview()
        
        # 如果正在录制，停止
        from ..core import SamplerState
        if service.get_state() == SamplerState.RECORDING:
            service.stop_telemetry()
        
        return ResponseBuilder.success(message="Recovered to initial state")
        
    except Exception as e:
        return ResponseBuilder.from_exception(e)


def setup_command_handlers(router):
    """
    设置所有命令处理器
    
    Args:
        router: MessageRouter实例
    """
    router.register(handle_get_info)
    router.register(handle_get_camera_info)
    router.register(handle_start_telemetry)
    router.register(handle_stop_telemetry)
    router.register(handle_start_preview)
    router.register(handle_stop_preview)
    router.register(handle_data_postprocess)
    router.register(handle_recover)

