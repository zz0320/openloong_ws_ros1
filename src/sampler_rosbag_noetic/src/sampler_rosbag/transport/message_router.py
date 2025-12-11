#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
消息路由模块

设计模式: 装饰器模式 + 策略模式
"""

from functools import wraps
from typing import Callable, Dict, Any, Optional
import rospy


def route_handler(cmd: str):
    """
    装饰器：注册消息处理器
    
    用法:
        @route_handler("START_TELEMETRY")
        def handle_start(data: dict, ctx: dict):
            return {"success": True}
    
    Args:
        cmd: 命令名称
    """
    def decorator(func: Callable):
        func._route_cmd = cmd  # 标记命令
        
        @wraps(func)
        def wrapper(*args, **kwargs):
            return func(*args, **kwargs)
        
        return wrapper
    return decorator


class MessageRouter:
    """
    基于装饰器的消息路由器
    
    特点:
    - 自动注册handler
    - 统一的响应格式
    - 内置错误处理
    """
    
    def __init__(self):
        """初始化路由器"""
        self._handlers: Dict[str, Callable] = {}
    
    def register(self, handler: Callable):
        """
        注册消息处理器
        
        Args:
            handler: 被@route_handler装饰的函数
        """
        if hasattr(handler, '_route_cmd'):
            cmd = handler._route_cmd
            self._handlers[cmd] = handler
            rospy.logdebug(f"Registered handler for command: {cmd}")
        else:
            raise ValueError("Handler must be decorated with @route_handler")
    
    def register_all(self, module_or_class):
        """
        注册模块或类中的所有handler
        
        Args:
            module_or_class: 模块或类对象
        """
        import inspect
        
        members = inspect.getmembers(module_or_class)
        
        for name, member in members:
            if hasattr(member, '_route_cmd'):
                self.register(member)
    
    def dispatch(
        self, 
        cmd: str, 
        data: Dict[str, Any], 
        context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        分发消息到对应处理器
        
        Args:
            cmd: 命令
            data: 消息数据
            context: 上下文（包含service等）
        
        Returns:
            处理结果
        
        Raises:
            ValueError: 未知命令
        """
        if cmd not in self._handlers:
            error_msg = f"Unknown command: {cmd}"
            rospy.logerr(error_msg)
            raise ValueError(error_msg)
        
        handler = self._handlers[cmd]
        
        try:
            rospy.loginfo(f"Dispatching command: {cmd}")
            
            # 调用处理器
            result = handler(data, context)
            
            rospy.loginfo(f"Command {cmd} completed successfully")
            
            return result
            
        except Exception as e:
            rospy.logerr(f"Error handling {cmd}: {e}")
            raise
    
    def get_registered_commands(self):
        """获取已注册的命令列表"""
        return list(self._handlers.keys())
    
    def has_handler(self, cmd: str) -> bool:
        """检查是否有对应的处理器"""
        return cmd in self._handlers


class ResponseBuilder:
    """响应构建器（工具类）"""
    
    @staticmethod
    def success(data: Optional[Dict[str, Any]] = None, message: str = ""):
        """构建成功响应"""
        return {
            "success": True,
            "message": message,
            "data": data or {}
        }
    
    @staticmethod
    def error(code: int = 500, message: str = "", details: Optional[str] = None):
        """构建错误响应"""
        response = {
            "success": False,
            "code": code,
            "message": message
        }
        if details:
            response["details"] = details
        return response
    
    @staticmethod
    def from_exception(e: Exception, code: int = 500):
        """从异常构建错误响应"""
        return ResponseBuilder.error(
            code=code,
            message=str(e),
            details=e.__class__.__name__
        )

