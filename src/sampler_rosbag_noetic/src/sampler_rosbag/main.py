#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
主入口模块（ROS1 Noetic版）

整合所有组件，启动采集服务
"""

import signal
import sys
import json

import rospy

from .business import SamplerService, setup_command_handlers
from .transport import MessageRouter, WebSocketServer
from .utils import SamplerConfig


class SamplerApp:
    """采集应用主类"""
    
    def __init__(self):
        """初始化应用"""
        # 初始化ROS节点
        rospy.init_node('sampler_rosbag', anonymous=False)
        
        # 从ROS参数服务器读取配置
        config = SamplerConfig.from_ros_params()
        
        # 打印配置摘要
        config.print_summary()
        
        # 创建采集服务
        self.service = SamplerService(config)
        self.config = config
        
        # 创建WebSocket服务器
        self.ws_server = WebSocketServer(
            port=config.websocket_port
        )
        
        # 创建消息路由器
        self.router = MessageRouter()
        setup_command_handlers(self.router)
        
        # 设置WebSocket回调
        self.ws_server.set_message_handler(self._handle_ws_message)
        self.ws_server.set_connection_handlers(
            on_open=self._on_ws_open,
            on_close=self._on_ws_close
        )
        
        # 运行标志
        self._running = False
        
        rospy.loginfo("SamplerApp initialized")
    
    def _handle_ws_message(self, websocket, msg_data: dict):
        """
        处理WebSocket消息
        
        Args:
            websocket: WebSocket连接
            msg_data: 消息数据
        """
        cmd = msg_data.get('cmd', 'UNKNOWN')
        mid = msg_data.get('mid', -1)
        data = msg_data.get('data') or {}
        
        # 构建上下文
        context = {
            'service': self.service,
            'stream_publisher': self.service.stream_publisher,
            'websocket': websocket,
            'ws_server': self.ws_server,
            'mid': mid
        }
        
        try:
            # 路由到对应的处理器
            result = self.router.dispatch(cmd, data, context)
            
            # 发送成功响应
            self.ws_server.send(
                websocket,
                cmd="ACK",
                msg_type="EmptyPayload" if not result.get('data') else "Payload",
                mid=mid,
                data=result.get('data', {})
            )
            
        except ValueError as e:
            # 未知命令 - 在事件循环中发送错误
            loop = self.ws_server.get_loop()
            if loop:
                import asyncio
                asyncio.run_coroutine_threadsafe(
                    self.ws_server.send_error(websocket, code=404, message=str(e), mid=mid),
                    loop
                )
        except Exception as e:
            # 其他错误
            loop = self.ws_server.get_loop()
            if loop:
                import asyncio
                asyncio.run_coroutine_threadsafe(
                    self.ws_server.send_error(websocket, code=500, message=f"Internal error: {str(e)}", mid=mid),
                    loop
                )
    
    def _on_ws_open(self, websocket):
        """WebSocket连接打开回调"""
        rospy.loginfo("WebSocket client connected")
    
    def _on_ws_close(self, websocket):
        """WebSocket连接关闭回调"""
        try:
            # 停止所有流
            self.service.stream_publisher.stop_all()
            
            # 停止预览
            self.service.stop_camera_preview()
            
            rospy.loginfo("WebSocket client disconnected, resources cleaned")
        except Exception as e:
            rospy.logerr(f"Error cleaning resources: {e}")
    
    def run(self):
        """运行应用（主入口）"""
        self._running = True
        
        # 设置信号处理
        def signal_handler(sig, frame):
            rospy.loginfo("Shutdown signal received")
            self._running = False
            rospy.signal_shutdown("User requested shutdown")
        
        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)
        
        # 启动WebSocket服务器
        self.ws_server.start()
        
        rospy.loginfo("SamplerApp running...")
        
        try:
            # ROS spin（处理回调）
            rate = rospy.Rate(100)  # 100Hz
            while not rospy.is_shutdown() and self._running:
                rate.sleep()
        except rospy.ROSInterruptException:
            pass
        finally:
            self._running = False
            
            # 停止WebSocket服务器
            self.ws_server.stop()
            
            # 清理服务
            self.service.cleanup()
            
            rospy.loginfo("SamplerApp stopped")


def main():
    """主函数"""
    try:
        app = SamplerApp()
        app.run()
    except rospy.ROSInterruptException:
        pass
    except KeyboardInterrupt:
        print("Interrupted by user")
    except Exception as e:
        print(f"Fatal error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()

