# -*- coding: utf-8 -*-
"""桌宠的轻量二维刚体物理引擎（纯 Python，不依赖第三方物理库）。

窗口桌宠只需要重力、空气阻力、屏幕边界碰撞、反弹、地面摩擦和休眠：
- 坐标与尺寸单位是像素，速度是像素 / 秒，位置为窗口左上角；
- ``PhysicsWorld.step(dt)`` 内部按固定最大步长切分，低帧率时也不会穿透边界；
- 物体在屏幕底部静止后进入休眠，调用方据此结束物理、恢复散步逻辑。

每个桌宠实例各自持有一份 ``PhysicsWorld`` / ``PhysicsBody``，互不影响。
"""
import math


class PhysicsBody:
    """一个矩形刚体（桌宠窗口）。

    参数里的 ``restitution`` / ``air_drag`` / ``friction`` / ``gravity_scale``
    允许每个桌宠单独设置；``restitution`` 0 表示落地不反弹，1 表示完全弹性。
    """

    def __init__(
        self,
        x,
        y,
        width,
        height,
        vx=0.0,
        vy=0.0,
        restitution=0.45,
        gravity_scale=1.0,
        air_drag=0.15,
        friction=6.0,
        bounce_threshold=55.0,
        sleep_speed=8.0,
    ):
        self.x = float(x)
        self.y = float(y)
        self.width = max(1.0, float(width))
        self.height = max(1.0, float(height))
        self.vx = float(vx or 0.0)
        self.vy = float(vy or 0.0)
        self.restitution = min(max(float(restitution), 0.0), 0.99)
        self.gravity_scale = max(0.0, float(gravity_scale))
        self.air_drag = max(0.0, float(air_drag))
        self.friction = max(0.0, float(friction))
        self.bounce_threshold = max(0.0, float(bounce_threshold))
        self.sleep_speed = max(0.0, float(sleep_speed))
        self.sleeping = False
        self.grounded = False

    def set_velocity(self, vx, vy):
        """设置速度并重新唤醒刚体。"""
        self.vx = float(vx or 0.0)
        self.vy = float(vy or 0.0)
        if self.vx or self.vy:
            self.sleeping = False

    def add_velocity(self, dvx, dvy):
        """叠加一个速度增量（如外力 / 冲量）并重新唤醒刚体。"""
        self.vx += float(dvx or 0.0)
        self.vy += float(dvy or 0.0)
        if self.vx or self.vy:
            self.sleeping = False

    def wake(self):
        self.sleeping = False


class PhysicsWorld:
    """管理若干刚体在可用桌面区域内的运动。

    ``left/top/right/bottom`` 与 ``QScreen.availableGeometry()`` 的坐标一致
    （right / bottom 是包含的边界像素），因此转换到屏幕矩形时不需要额外偏移。
    """

    # 单帧最多模拟 100ms，避免窗口被拖动或系统卡顿后瞬移
    MAX_FRAME_DT = 0.1
    # 子步长上限约 1/120s，高速抛掷也不会穿过屏幕边缘
    MAX_STEP = 1.0 / 120.0
    MAX_SUBSTEPS = 16

    def __init__(
        self,
        left=0.0,
        top=0.0,
        right=1920.0,
        bottom=1080.0,
        gravity=2200.0,
    ):
        self.left = float(left)
        self.top = float(top)
        self.right = float(right)
        self.bottom = float(bottom)
        self.gravity = float(gravity)
        self.bodies = []

    def set_bounds(self, left, top, right, bottom):
        """更新可用桌面区域（切换分辨率或任务栏变化后可实时同步）。"""
        self.left = float(left)
        self.top = float(top)
        self.right = max(self.left, float(right))
        self.bottom = max(self.top, float(bottom))

    def add_body(self, body):
        if body not in self.bodies:
            self.bodies.append(body)
        return body

    def remove_body(self, body):
        if body in self.bodies:
            self.bodies.remove(body)

    def step(self, dt):
        """推进 dt 秒；非法或非正的时间增量会被忽略。"""
        try:
            dt = float(dt)
        except (TypeError, ValueError):
            return
        if not math.isfinite(dt) or dt <= 0.0:
            return

        dt = min(dt, self.MAX_FRAME_DT)
        substeps = max(1, math.ceil(dt / self.MAX_STEP))
        substeps = min(substeps, self.MAX_SUBSTEPS)
        h = dt / substeps
        for _ in range(substeps):
            for body in tuple(self.bodies):
                self._step_body(body, h)

    def _step_body(self, body, h):
        if body.sleeping:
            return

        # 重力 + 空气阻力（仅影响空中阶段；地面摩擦在碰撞后单独处理）
        if body.gravity_scale:
            body.vy += self.gravity * body.gravity_scale * h
        if body.air_drag:
            drag = max(0.0, 1.0 - body.air_drag * h)
            body.vx *= drag
            body.vy *= drag

        # 水平方向：先积分，再约束在左右屏幕边界内并反弹
        max_x = max(self.left, self.right - body.width)
        body.x += body.vx * h
        if body.x < self.left:
            body.x = self.left
            if body.vx < 0:
                body.vx = -body.vx * body.restitution
        elif body.x > max_x:
            body.x = max_x
            if body.vx > 0:
                body.vx = -body.vx * body.restitution

        # 垂直方向：顶部天花板与底部地面
        max_y = max(self.top, self.bottom - body.height)
        body.y += body.vy * h
        grounded = False
        if body.y < self.top:
            body.y = self.top
            if body.vy < 0:
                body.vy = -body.vy * body.restitution
                if abs(body.vy) < body.bounce_threshold:
                    body.vy = 0.0
        if body.y >= max_y:
            body.y = max_y
            if body.vy > 0:
                if body.vy > body.bounce_threshold:
                    body.vy = -body.vy * body.restitution
                else:
                    # 速度太小就不再弹跳，否则会在落点无限抖动
                    body.vy = 0.0
                    grounded = True
            elif body.vy == 0:
                grounded = True

        if grounded:
            if body.friction > 0:
                body.vx *= max(0.0, 1.0 - body.friction * h)
            if abs(body.vx) <= body.sleep_speed and abs(body.vy) <= body.sleep_speed:
                body.vx = 0.0
                body.vy = 0.0
                body.sleeping = True

        body.grounded = grounded
