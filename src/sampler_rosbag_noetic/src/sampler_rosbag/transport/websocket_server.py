#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
WebSocket服务器模块（ROS1版）

使用asyncio + websockets
"""

import asyncio
import json
import websockets
from websockets.server import WebSocketServerProtocol
from websockets.exceptions import ConnectionClosed
from typing import Optional, Dict, Any, Callable
import threading
import rospy


class WebSocketServer:
    """WebSocket服务器"""
    
    def __init__(self, host: str = "0.0.0.0", port: int = 18780):
        """
        初始化WebSocket服务器
        
        Args:
            host: 监听地址
            port: 监听端口
        """
        self.host = host
        self.port = port
        
        # 服务器实例
        self._server = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        
        # 连接管理
        self._active_connection: Optional[WebSocketServerProtocol] = None
        
        # 消息处理回调
        self._message_handler: Optional[Callable] = None
        self._connection_open_handler: Optional[Callable] = None
        self._connection_close_handler: Optional[Callable] = None
        
        # 发送锁
        self._send_lock: Optional[asyncio.Lock] = None
    
    def set_message_handler(self, handler: Callable):
        """设置消息处理回调"""
        self._message_handler = handler
    
    def set_connection_handlers(
        self, 
        on_open: Optional[Callable] = None,
        on_close: Optional[Callable] = None
    ):
        """设置连接打开/关闭回调"""
        self._connection_open_handler = on_open
        self._connection_close_handler = on_close
    
    def start(self):
        """启动WebSocket服务器（在独立线程中运行）"""
        if self._thread and self._thread.is_alive():
            rospy.logwarn("Server already running")
            return
        
        self._thread = threading.Thread(target=self._run_server, daemon=True)
        self._thread.start()
        rospy.loginfo(f"WebSocket server starting on ws://{self.host}:{self.port}")
    
    def _run_server(self):
        """在独立线程中运行服务器"""
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        
        self._send_lock = asyncio.Lock()
        
        try:
            self._loop.run_until_complete(self._start_server())
            self._loop.run_forever()
        except Exception as e:
            rospy.logerr(f"WebSocket server error: {e}")
        finally:
            self._loop.close()
    
    async def _start_server(self):
        """启动服务器"""
        server_config = {
            "ping_interval": None,
            "ping_timeout": None,
            "max_size": 2**26,  # 64MB
            "max_queue": 32,
            "close_timeout": None,
        }
        
        self._server = await websockets.serve(
            self._handle_connection,
            self.host,
            self.port,
            **server_config
        )
        
        rospy.loginfo(f"WebSocket server started on ws://{self.host}:{self.port}")
    
    def stop(self):
        """停止WebSocket服务器"""
        if self._loop and self._server:
            self._loop.call_soon_threadsafe(self._stop_server)
        
        if self._thread:
            self._thread.join(timeout=5.0)
            self._thread = None
        
        rospy.loginfo("WebSocket server stopped")
    
    def _stop_server(self):
        """停止服务器（在事件循环中调用）"""
        if self._server:
            self._server.close()
        if self._loop:
            self._loop.stop()
    
    async def _handle_connection(self, websocket: WebSocketServerProtocol):
        """处理WebSocket连接"""
        try:
            self._active_connection = websocket
            rospy.loginfo(f"Client connected: {websocket.remote_address}")
            
            if self._connection_open_handler:
                self._connection_open_handler(websocket)
            
            async for message in websocket:
                await self._handle_message(websocket, message)
                
        except ConnectionClosed as e:
            rospy.loginfo(f"Connection closed: {e.code} {e.reason}")
        except Exception as e:
            rospy.logerr(f"Connection error: {e}")
        finally:
            if self._connection_close_handler:
                self._connection_close_handler(websocket)
            
            if self._active_connection == websocket:
                self._active_connection = None
            
            rospy.loginfo("Client disconnected")
    
    async def _handle_message(self, websocket: WebSocketServerProtocol, message: str):
        """处理接收到的消息"""
        try:
            msg_data = json.loads(message)
            
            rospy.logdebug(f"Received: {msg_data.get('cmd', 'UNKNOWN')}")
            
            if self._message_handler:
                response = self._message_handler(websocket, msg_data)
                if response:
                    await self._send_response(websocket, response)
            
        except json.JSONDecodeError:
            rospy.logerr("Invalid JSON message")
            await self.send_error(websocket, code=400, message="Invalid JSON format")
        except Exception as e:
            rospy.logerr(f"Message handling error: {e}")
            await self.send_error(websocket, code=500, message=f"Internal error: {str(e)}")
    
    async def _send_response(self, websocket, response):
        """发送响应"""
        if isinstance(response, dict):
            await websocket.send(json.dumps(response))
    
    def send(
        self, 
        websocket: Optional[WebSocketServerProtocol], 
        cmd: str, 
        msg_type: str, 
        mid: int,
        data: Dict[str, Any]
    ):
        """
        发送消息（线程安全）
        
        Args:
            websocket: WebSocket连接
            cmd: 命令
            msg_type: 消息类型
            mid: 消息ID
            data: 数据
        """
        ws = websocket or self._active_connection
        
        if not ws:
            rospy.logwarn("Cannot send: no active connection")
            return False
        
        if self._loop:
            asyncio.run_coroutine_threadsafe(
                self._send_async(ws, cmd, msg_type, mid, data),
                self._loop
            )
            return True
        return False
    
    async def _send_async(
        self, 
        websocket: WebSocketServerProtocol, 
        cmd: str, 
        msg_type: str, 
        mid: int,
        data: Dict[str, Any]
    ):
        """异步发送消息"""
        async with self._send_lock:
            try:
                message = {
                    "cmd": cmd,
                    "mid": mid,
                    "type": msg_type,
                    "data": data
                }
                
                message_str = json.dumps(message)
                await websocket.send(message_str)
                
                msg_size = len(message_str)
                if cmd == "SEND_SAMPLER_PROCESS":
                    rospy.loginfo(f"Sent progress: {data}")
                elif msg_size > 1024:
                    rospy.logdebug(f"Sent: {cmd} ({msg_size} bytes)")
                else:
                    rospy.logdebug(f"Sent: {cmd}")
                
                return True
                
            except ConnectionClosed:
                rospy.logwarn("Send failed: connection closed")
                return False
            except Exception as e:
                rospy.logerr(f"Send error: {e}")
                return False
    
    async def send_error(
        self,
        websocket: Optional[WebSocketServerProtocol],
        code: int = 500,
        message: str = "",
        mid: int = -1
    ):
        """发送错误响应"""
        ws = websocket or self._active_connection
        if ws:
            await self._send_async(
                ws,
                cmd="ERROR",
                msg_type="ErrorPayload",
                mid=mid,
                data={"code": code, "message": message}
            )
    
    def get_active_connection(self) -> Optional[WebSocketServerProtocol]:
        """获取当前活跃的连接"""
        return self._active_connection
    
    def get_loop(self) -> Optional[asyncio.AbstractEventLoop]:
        """获取事件循环"""
        return self._loop

